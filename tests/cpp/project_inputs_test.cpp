#include "cli/artifact_digest.hpp"
#include "cli/project_fingerprints_internal.hpp"
#include "cli/project_manifest_strings.hpp"
#include "cli/project_package_sources_internal.hpp"
#include "cli/project_path_identity_internal.hpp"
#include "private_fixture_directory.hpp"

#include <array>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace {
namespace fs = std::filesystem;
using nebula::cli::project_detail::path_is_within;

void require(bool ok, const char *message) {
  if (!ok)
    throw std::runtime_error(message);
}

void test_dependency_paths() {
  using nebula::cli::project_detail::decode_dependency_path;
  using nebula::cli::project_detail::unquoted_delimiter;
  std::string path = R"(../\u5DE5\u7a0b, #\U0001F680)";
  require(decode_dependency_path(path) && path == "../\xe5\xb7\xa5\xe7\xa8\x8b, #\xf0\x9f\x9a\x80",
          "Unicode dependency path changed");
  path = R"(dir\\u0061\"\\)";
  require(decode_dependency_path(path) && path == "dir\\u0061\"\\", "path decoded twice");
  for (std::string invalid : {R"(\u123)", R"(\uZZZZ)", R"(\ud800)", R"(\U00110000)", R"(\u0000)",
                              R"(\u000A)", R"(\)", R"(\q)"}) {
    const auto saved = invalid;
    require(!decode_dependency_path(invalid) && invalid == saved, "invalid path escape accepted");
  }
  using nebula::cli::project_detail::native_windows_dependency_path;
  require(native_windows_dependency_path(R"(C:\Users\name\package)") &&
            native_windows_dependency_path(R"(\\server\share\package)") &&
            !native_windows_dependency_path(R"(C:\\Users\\name)") &&
            !native_windows_dependency_path(R"(\\\\server\\share)") &&
            !native_windows_dependency_path(R"(\\u0061)"),
          "native and escaped Windows path prefixes were confused");
  path = R"(C:\\Users\\name\\package)";
  require(decode_dependency_path(path) && path == R"(C:\Users\name\package)",
          "escaped Windows path was not decoded");
#if defined(_WIN32)
  require(decode_dependency_path(path) && path == R"(C:\Users\name\package)",
          "native Windows separators were treated as escapes");
#endif
  path = R"(\x41\u0023\U0000002c)";
  require(decode_dependency_path(path) && path == "A#,", "escaped delimiters changed");
  path = std::string("a\0b", 3);
  require(!decode_dependency_path(path), "embedded NUL accepted in a path");
  const std::string table = R"(path = "a,b#c\"d\\", other = "value" # comment)";
  require(unquoted_delimiter(table, ',') == table.rfind(','), "quoted comma split a field");
  require(unquoted_delimiter(table, '#') == table.rfind('#'),
          "comment swallowed after backslashes");
}

void test_containment(const fs::path &root) {
  const auto pkg = root / "pkg";
  fs::create_directory(pkg);
  fs::create_directory(root / "pkg-other");
  require(path_is_within(pkg, pkg), "root must contain itself");
  using nebula::cli::project_detail::path_dependency_root;
  const auto sibling = path_dependency_root(pkg / ".." / "pkg-other");
  require(fs::equivalent(sibling, root / "pkg-other"), "sibling package identity changed");
  require(path_is_within(pkg / "src" / "generated.hpp", pkg), "missing leaf under package");
  require(!path_is_within(root / "pkg-other", pkg), "sibling sharing the package prefix");
  require(!path_is_within(pkg / "src" / ".." / ".." / "file", pkg), "parent traversal");
#if defined(_WIN32)
  require(!path_is_within("D:/src/input.nb", "C:/src"), "unrelated volume roots");
  require(sibling == fs::absolute(root / "pkg-other"), "sibling path kept redundant components");
  const fs::path literal = LR"(\\?\C:\pkg\..\dependency)";
  require(path_dependency_root(literal) == literal, "verbatim path was rewritten");
#else
  fs::create_directory_symlink(root / "pkg-other", pkg / "other");
  fs::create_directory_symlink(pkg, root / "alias");
  require(!path_is_within(pkg / "other" / "input.nb", pkg), "outside directory link");
  require(fs::equivalent(path_dependency_root(pkg / "other" / ".."), root),
          "parent after a symlink must be resolved by the filesystem");
  require(path_is_within(root / "alias" / "input.nb", pkg), "canonical root alias");
  fs::create_directory_symlink("loop", pkg / "loop");
  require(!path_is_within(pkg / "loop" / "input.nb", pkg), "unresolvable ancestor");
#endif
}

void test_package_inputs(const fs::path &root) {
  using nebula::cli::project_detail::collect_package_build_inputs;
  using nebula::cli::project_detail::collect_package_source_files;
  LockedPackage package;
  package.root = fs::absolute(root / "project").lexically_normal();
  package.manifest_path = package.root / "nebula.toml";
  PackageManifest manifest;
  manifest.host_cxx = {"host.cpp"};
  require(fs::create_directories(package.root / manifest.src_dir), "create package tree");
  const auto entry = package.root / manifest.entry;
  const auto host = package.root / "host.cpp";
  for (const auto &file : {entry, host, package.manifest_path}) {
    std::ofstream out(file, std::ios::binary);
    out << '\n';
    out.close();
    require(out.good(), "write package input");
  }

  std::string detail;
  const std::vector<fs::path> sources{host, entry};
  const std::vector<fs::path> expected{host, package.manifest_path, entry};
  require(collect_package_source_files(package, manifest, &detail) == sources && detail.empty(),
          "source collection must not add the manifest to the lock fingerprint");
  require(collect_package_build_inputs(package, manifest, detail) == expected && detail.empty(),
          "manifest must appear in generic path order");
  manifest.native.include_dirs = {"."};
  require(collect_package_build_inputs(package, manifest, detail) == expected && detail.empty(),
          "an include root must not bind the manifest or entry twice");
  manifest.native.include_dirs.clear();
  package.manifest_path.clear();
  require(collect_package_build_inputs(package, manifest, detail) == sources && detail.empty(),
          "a missing manifest path must not introduce an empty input");
  manifest.host_cxx.push_back("missing.cpp");
  (void)collect_package_build_inputs(package, manifest, detail);
  require(!detail.empty(), "partial collection must preserve the original error");
}

void test_loaded_inputs(const fs::path &root) {
  using nebula::cli::project_detail::absolute_normalized;
  using nebula::cli::project_detail::finalize_build_inputs;
  using Kind = nebula::cli::project_detail::BuildInputConflict::Kind;
  const auto write = [&](const char *name, std::string text) {
    const auto path = root / name;
    std::ofstream out(path, std::ios::binary);
    out << text;
    out.close();
    require(out.good(), "write project source");
    nebula::frontend::SourceFile source;
    source.path = path.string();
    source.text = std::move(text);
    return source;
  };
  const auto z = write("z.nb", "module z\r\n");
  const auto a = write("a.nb", "module a\n");
  const auto digest = [](const auto &source) {
    const auto path = absolute_normalized(source.path);
    const auto disk = nebula::cli::sha256_file(path);
    require(disk.ok(), "read fixture digest");
    return BuildInputFileIdentity{path, disk.value->size, disk.value->sha256};
  };
  const auto first = digest(z);
  const auto second = digest(a);
  const auto entry = [](const auto &id) {
    return "input.role=loaded_source\ninput.path=" + id.path.generic_string() +
           "\ninput.size=" + std::to_string(id.size) + "\ninput.sha256=" + id.sha256 + "\n";
  };

  LoadedProjectInput input;
  input.sources = {z, a, z};
  std::ostringstream seed;
  require(!finalize_build_inputs(input, seed), "standalone and repeated sources");
  require(seed.str() == entry(first) + entry(second), "cache seed must follow first source order");
  const auto &files = input.build_input_identities;
  require(files.size() == 2 && files[0].path == second.path && files[1].path == first.path,
          "bound inputs must be sorted and unique");

  input.build_input_identities = {first, first};
  seed.str("");
  require(!finalize_build_inputs(input, seed), "overlapping package and source inputs");
  require(files.size() == 2 && seed.str() == entry(second), "package file was rebound as source");

  auto different = first;
  different.sha256 = second.sha256;
  input.build_input_identities = {different, first};
  auto conflict = finalize_build_inputs(input, seed);
  require(conflict && conflict->kind == Kind::ConflictingSource && conflict->path == first.path,
          "a later matching observation must not replace the original snapshot");
  input.build_input_identities = {first, different};
  conflict = finalize_build_inputs(input, seed);
  require(conflict && conflict->kind == Kind::ConflictingInput && conflict->path == first.path,
          "a later inconsistent observation must survive the index");
  input.sources.clear();
  different = first;
  ++different.size;
  input.build_input_identities = {first, different};
  conflict = finalize_build_inputs(input, seed);
  require(conflict && conflict->kind == Kind::ConflictingInput, "conflicting non-source sizes");

  input.sources = {z};
  input.build_input_identities = {first};
  write("z.nb", "module y\r\n");
  conflict = finalize_build_inputs(input, seed);
  require(conflict && conflict->kind == Kind::ChangedSource && conflict->path == first.path,
          "a matching cached identity must not bypass the current disk digest");
}

void test_digest() {
  nebula::cli::Sha256Digest digest;
  std::array<std::uint8_t, 1000> bytes{};
  bytes.fill('a');
  for (int i = 0; i < 1000; ++i)
    digest.update(bytes);
  require(digest.finish_hex() ==
              "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0",
          "million-a SHA-256 vector");
  bool rejected = false;
  try {
    digest.update({});
  } catch (const std::logic_error &) {
    rejected = true;
  }
  require(rejected, "post-finalization updates must fail");
  try {
    (void)digest.finish_hex();
  } catch (const std::logic_error &) {
    return;
  }
  throw std::runtime_error("repeated finalization must fail");
}
} // namespace

int main() {
  test_dependency_paths();
  test_digest();
  nebula::test::PrivateFixtureDirectory fixture("inputs");
  test_package_inputs(fixture.path());
  test_loaded_inputs(fixture.path());
  test_containment(fixture.path());
  return 0;
}
