#include "cli/hosted_native_dependencies.hpp"
#include "private_fixture_directory.hpp"

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace {

namespace fs = std::filesystem;

void expect(bool condition, const std::string &message) {
  if (!condition)
    throw std::runtime_error(message);
}

void write_file(const fs::path &path, std::string_view contents) {
  std::ofstream output(path, std::ios::binary | std::ios::trunc);
  expect(static_cast<bool>(output), "could not create test file: " + path.string());
  output.write(contents.data(), static_cast<std::streamsize>(contents.size()));
  output.close();
  expect(!output.fail(), "could not finish test file: " + path.string());
#if !defined(_WIN32)
  fs::permissions(path, fs::perms::owner_read | fs::perms::owner_write, fs::perm_options::replace);
#endif
}

fs::path require_canonical(const fs::path &path) {
  std::error_code error;
  fs::path result = fs::canonical(path, error);
  expect(!error, "could not canonicalize test path: " + error.message());
  return result;
}

void parser_contract() {
  const std::string depfile =
    "nebula_dependency_target_0_7: /tmp/source.cpp path\\ with\\ spaces.hpp \\\n"
    " hash\\#name.inc dollar$$name C:/sdk/header.h\n";
  const auto parsed = nebula::cli::detail::parse_make_dependency_rule(
    depfile, "nebula_dependency_target_0_7", 16U, 4096U);
  expect(parsed.ok(), "valid dependency rule was rejected: " + parsed.detail);
  const std::vector<std::string> expected = {"/tmp/source.cpp", "path with spaces.hpp",
                                             "hash#name.inc", "dollar$name", "C:/sdk/header.h"};
  expect(parsed.dependencies == expected, "dependency rule escaping was decoded incorrectly");

  const auto wrong_target =
    nebula::cli::detail::parse_make_dependency_rule(depfile, "other_target", 16U, 4096U);
  expect(!wrong_target.ok(), "mismatched dependency target was accepted");
  const auto multiple_rules = nebula::cli::detail::parse_make_dependency_rule(
    "target: one\nother: two\n", "target", 16U, 4096U);
  expect(!multiple_rules.ok(), "multiple dependency rules were accepted");
  const auto bounded =
    nebula::cli::detail::parse_make_dependency_rule("target: one two\n", "target", 1U, 4096U);
  expect(!bounded.ok(), "dependency count limit was ignored");
  const std::string with_nul("target: one\0two", 15U);
  const auto nul = nebula::cli::detail::parse_make_dependency_rule(with_nul, "target", 16U, 4096U);
  expect(!nul.ok(), "NUL-containing dependency rule was accepted");
}

void compiled_paths_contract() {
  nebula::test::PrivateFixtureDirectory fixture("dependency-order");
  const fs::path root = require_canonical(fixture.path());
  const auto scratch = root / "scratch";
  std::error_code error;
  nebula::test::create_fixture_directories({scratch, root / "peer"}, error);
  expect(!error, "could not create dependency ordering fixture");

  const std::vector<fs::path> expected = {
    root / "peer.h", root / "peer" / "leaf.h", root / "peer0.h"};
  std::size_t encoded_bytes = 0U;
  for (const auto &path : expected) {
    write_file(path, path.filename().string());
    encoded_bytes += path.generic_string().size();
  }

  const auto collect = [&](std::string_view names,
                           const nebula::cli::HostedNativeDependencyLimits &limits) {
    const auto first = scratch / "first.d";
    const auto second = scratch / "second.d";
    write_file(first, "first: " + std::string(names) + "\n");
    write_file(second, "second: peer.h\n");
    auto result = nebula::cli::collect_compiled_hosted_native_dependencies(
      {{first, "first", std::nullopt}, {second, "second", std::nullopt}}, root, scratch, limits);
    expect(fs::is_empty(scratch), "dependency collector left depfiles behind");
    return result;
  };

  // A bytewise sort puts '.' before '/', even though the path component
  // 'peer' is a prefix of 'peer.h'. The second rule repeats one dependency.
  constexpr std::string_view rule = "peer0.h peer/leaf.h peer.h";
  nebula::cli::HostedNativeDependencyLimits limits;
  limits.max_dependencies = 4U;
  limits.max_encoded_path_bytes = encoded_bytes + expected.front().generic_string().size();
  const auto exact = collect(rule, limits);
  expect(exact.ok(), "exact dependency limits failed: " + exact.detail);
  expect(exact.snapshot->files.size() == expected.size(), "duplicate dependency was retained");
  for (std::size_t i = 0; i < expected.size(); ++i)
    expect(exact.snapshot->files[i].canonical_path == expected[i], "generic dependency order changed");

  --limits.max_dependencies;
  const auto too_many = collect(rule, limits);
  expect(!too_many.ok() && too_many.exit_code == 125, "duplicate did not count toward path limit");
  ++limits.max_dependencies;
  --limits.max_encoded_path_bytes;
  const auto too_long = collect(rule, limits);
  expect(!too_long.ok() && too_long.exit_code == 125, "duplicate did not count toward byte limit");

  const auto reordered = collect("peer/./leaf.h peer/../peer.h peer0.h", {});
  expect(reordered.ok() && *reordered.snapshot == *exact.snapshot,
         "equivalent paths changed the dependency snapshot: " + reordered.detail);

#if !defined(_WIN32)
  nebula::test::create_fixture_directories({root / "aliases", root / "peer" / "child"}, error);
  expect(!error, "could not create dependency link fixture");
  fs::create_directory_symlink("../peer/child", root / "aliases" / "relative");
  fs::create_directory_symlink(root / "aliases", root / "absolute");
  fs::create_symlink("peer0.h", root / "file-link");
  const auto linked = collect("absolute/relative/../leaf.h file-link peer.h", {});
  expect(linked.ok() && *linked.snapshot == *exact.snapshot,
         "linked parent or unresolved suffix changed the dependency snapshot: " + linked.detail);
#endif
}

void discovery_contract(const fs::path &self) {
  nebula::test::PrivateFixtureDirectory fixture("hosted-dependencies");
  const auto &root = fixture.path();
  std::error_code cleanup_error;
  nebula::test::create_fixture_directories({root / "scratch"}, cleanup_error);
  expect(!cleanup_error, "could not create a private dependency test directory");

  const fs::path source = root / "host.cpp";
  const fs::path header = root / "answer with space.hpp";
  const fs::path fragment = root / "answer_fragment";
  write_file(source, "#include <cstdint>\n#include <cstdio>\n#include <string>\n"
                     "#include \"answer with space.hpp\"\n"
                     "std::int64_t answer() { return NEBULA_DEPENDENCY_ANSWER; }\n"
                     "int main(int argc, char **argv) {\n"
                     "  return std::puts(std::string(argv[argc - 1]).c_str()) < 0;\n"
                     "}\n");
  write_file(header, "#pragma once\n#include \"answer_fragment\"\n");
  write_file(fragment, "#define NEBULA_DEPENDENCY_ANSWER 41\n");

  nebula::cli::HostedToolchainRequest request;
  request.self_executable = self;
  const char *configured_compiler = std::getenv("CXX");
  request.compiler_command = configured_compiler != nullptr && *configured_compiler != '\0'
                               ? configured_compiler
                               : "clang++";
  auto resolved = nebula::cli::resolve_hosted_toolchain(request);
  expect(resolved.ok(),
         "could not resolve hosted compiler for dependency test: " + resolved.detail);

  nebula::cli::HostedNativeDependencyUnit unit;
  unit.source = require_canonical(source);
  unit.compiler_arguments = {resolved.value->cxx_standard_flag(),
                             "-I" + require_canonical(root).string()};
  auto discovered =
    nebula::cli::discover_hosted_native_dependencies(*resolved.value, {unit}, root / "scratch");
  expect(discovered.ok(), "dependency discovery failed: " + discovered.detail);
  expect(discovered.snapshot->identity_sha256.size() == 64U,
         "dependency snapshot did not produce a SHA-256 identity");

  const auto contains = [&](const fs::path &wanted) {
    return std::any_of(discovered.snapshot->files.begin(), discovered.snapshot->files.end(),
                       [&](const nebula::cli::HostedNativeDependencyFile &file) {
                         return file.canonical_path == require_canonical(wanted);
                       });
  };
  expect(contains(source), "translation unit is missing from discovered dependency closure");
  expect(contains(header), "space-containing adjacent header is missing from dependency closure");
  expect(contains(fragment), "extensionless transitive include is missing from dependency closure");

  const fs::path compiled_depfile = root / "scratch" / "compiled.d";
  const fs::path compiled_object = root / "compiled.o";
  const std::string compiled_target = "nebula_compiled_dependency_target";
  const std::vector<std::string> compile_command = {
    resolved.value->compiler_argv0(),
    resolved.value->cxx_standard_flag(),
    "-I" + require_canonical(root).string(),
    "-MD",
    "-MF",
    compiled_depfile.string(),
    "-MT",
    compiled_target,
    "-c",
    unit.source.string(),
    "-o",
    compiled_object.string(),
  };
  const nebula::cli::HostProcessResult compiled =
    resolved.value->execute(resolved.value->compiler().executable, compile_command, 30'000U);
  std::string compile_error;
  const int compile_exit = nebula::cli::host_process_compatible_exit_code(compiled, compile_error);
  expect(compile_exit == 0 && compile_error.empty(),
         "actual dependency-producing compilation failed: " + compile_error);
  const auto compiled_dependencies = nebula::cli::collect_compiled_hosted_native_dependencies(
    {{compiled_depfile, compiled_target, std::nullopt}}, resolved.value->working_directory(),
    root / "scratch");
  expect(compiled_dependencies.ok(),
         "compiled dependency collection failed: " + compiled_dependencies.detail);
  expect(*compiled_dependencies.snapshot == *discovered.snapshot,
         "actual compilation dependencies differ from the stable pre-scan");
  const fs::path executable = root / "linked.exe";
  auto link_command = resolved.value->cxx_link_command();
  link_command.insert(link_command.end(), {compiled_object.string(), "-o", executable.string()});
  const auto linked =
    resolved.value->execute(resolved.value->compiler().executable, link_command, 30'000U);
  std::string link_error;
  const int link_exit = nebula::cli::host_process_compatible_exit_code(linked, link_error);
  expect(link_exit == 0 && link_error.empty() && fs::is_regular_file(executable),
         "hosted C++ object link failed: " + link_error + linked.stderr_data);
  fs::remove(compiled_object, cleanup_error);
  expect(!cleanup_error, "could not remove dependency-test object file");

  for (const std::string &conflicting_flag :
       {std::string("-dependency-file"), std::string("-Xclang=-dependency-file")}) {
    nebula::cli::HostedNativeDependencyUnit conflicting = unit;
    conflicting.compiler_arguments.push_back(conflicting_flag);
    const auto conflicting_result = nebula::cli::discover_hosted_native_dependencies(
      *resolved.value, {conflicting}, root / "scratch");
    expect(!conflicting_result.ok() && conflicting_result.exit_code == 125,
           "dependency-output override flag was accepted: " + conflicting_flag);
  }

  const std::string first_identity = discovered.snapshot->identity_sha256;
  write_file(fragment, "#define NEBULA_DEPENDENCY_ANSWER 42\n");
  discovered =
    nebula::cli::discover_hosted_native_dependencies(*resolved.value, {unit}, root / "scratch");
  expect(discovered.ok(), "dependency rediscovery failed: " + discovered.detail);
  expect(discovered.snapshot->identity_sha256 != first_identity,
         "same-size dependency mutation did not change the closure identity");

  nebula::cli::HostedNativeDependencyLimits limited;
  limited.max_dependencies = 1U;
  const auto rejected = nebula::cli::discover_hosted_native_dependencies(*resolved.value, {unit},
                                                                         root / "scratch", limited);
  expect(!rejected.ok() && rejected.exit_code == 125,
         "dependency capacity limit did not fail explicitly");

#if !defined(_WIN32)
  const fs::path unsafe_directory = root / "shared-writable";
  fs::create_directory(unsafe_directory, cleanup_error);
  expect(!cleanup_error, "could not create unsafe dependency-directory fixture");
  fs::permissions(unsafe_directory, fs::perms::all, fs::perm_options::replace, cleanup_error);
  expect(!cleanup_error, "could not make dependency-directory fixture shared-writable");
  const fs::path unsafe_source = unsafe_directory / "unsafe.cpp";
  write_file(unsafe_source, "int unsafe_dependency_fixture() { return 0; }\n");
  nebula::cli::HostedNativeDependencyUnit unsafe_unit;
  unsafe_unit.source = unsafe_source;
  unsafe_unit.compiler_arguments = {resolved.value->cxx_standard_flag()};
  const auto unsafe_result = nebula::cli::discover_hosted_native_dependencies(
    *resolved.value, {unsafe_unit}, root / "scratch");
  expect(!unsafe_result.ok() && unsafe_result.exit_code == 125 &&
           unsafe_result.detail.find("non-sticky and world-writable") != std::string::npos,
         "dependency discovery accepted an other-UID replaceable path spelling");
  fs::permissions(unsafe_directory, fs::perms::owner_all, fs::perm_options::replace, cleanup_error);
  expect(!cleanup_error, "could not restore dependency-directory fixture permissions");
#endif

  expect(fs::is_empty(root / "scratch"), "dependency discovery left temporary depfiles behind");
}

} // namespace

int main(int argc, char **argv) {
  try {
    parser_contract();
    compiled_paths_contract();
    expect(argc > 0 && argv != nullptr && argv[0] != nullptr && argv[0][0] != '\0',
           "test executable path is unavailable");
    discovery_contract(require_canonical(argv[0]));
  } catch (const std::exception &error) {
    std::cerr << "hosted native dependency test failure: " << error.what() << '\n';
    return 1;
  }
  return 0;
}
