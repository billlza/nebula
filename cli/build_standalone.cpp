#include "cli/build_standalone.hpp"

#include "cli/artifact_digest.hpp"
#include "cli/atomic_file.hpp"
#include "cli/elf_object.hpp"
#include "cli/log_value.hpp"
#include "cli/path_security.hpp"
#include "cli/staged_file.hpp"
#include "codegen/wasm_backend.hpp"
#include "codegen/x86_64/native.hpp"

#include <algorithm>
#include <cstring>
#include <iostream>

namespace {
namespace wasm = nebula::codegen::wasm;

// Single writer per destination. A native object may coexist with a
// bootstrap build, whose metadata must never be silently invalidated.
bool publish(const fs::path &path, std::string_view bytes, bool native, std::string &detail) {
  using namespace nebula::cli;
  if (path.extension() != (native ? ".o" : ".wasm")) {
    detail = native ? "the object path must end in .o" : "the output path must end in .wasm";
    return false;
  }
  auto parent = path.parent_path();
  if (parent.empty())
    parent = ".";
  if (auto error = create_output_directories(parent)) {
    detail = error.message();
    return false;
  }
  std::error_code ec;
  const auto directory = fs::canonical(parent, ec);
  if (ec) {
    detail = ec.message();
    return false;
  }
#if !defined(_WIN32)
  if (!validate_owner_controlled_directory_chain(directory, detail))
    return false;
#endif
  const auto dest = directory / path.filename();
  const auto limit = native ? kMaxFreestandingObjectBytes : wasm::max_bytes;
  const auto prior = read_stable_file_prefix(dest, limit, limit);
  if (!prior.ok()) {
    if (prior.error == FileDigestErrorCode::Missing)
      return create_file_atomically(dest, bytes, detail);
    detail = prior.detail;
    return false;
  }
  const auto &old = prior.value->bytes;
  if (native) {
    if (old.size() == bytes.size() && !old.empty() &&
        std::memcmp(old.data(), bytes.data(), bytes.size()) == 0)
      return true;
    detail = "destination contains different bytes; use a fresh .o path";
    return false;
  }
  if (old.size() < wasm::header.size() ||
      !std::equal(wasm::header.begin(), wasm::header.end(), old.begin())) {
    detail = "refusing to replace a non-module output";
    return false;
  }
  // Read the byte representation through char without copying the entire old module.
  const std::string_view expected(reinterpret_cast<const char *>(old.data()), old.size());
  return expected == bytes || replace_matching_file_atomically(dest, expected, bytes, detail);
}
} // namespace

CliCommandResult build_standalone(const LoadedCompileInput &loaded,
                                  const nebula::nir::Program &program,
                                  const nebula::passes::RepOwnerResult &owners,
                                  const fs::path &output, const CliOptions &options) {
  using namespace nebula::frontend;
  const bool native = options.artifact_kind == BuildArtifactKind::NativeObject;
  const auto fail = [&](const char *code, std::string detail, Span span = {}) {
    auto diag = make_cli_diag(Severity::Error, code,
                              native ? "native object build failed" : "WebAssembly build failed",
                              DiagnosticStage::Build, DiagnosticRisk::High, std::move(detail),
                              native ? "no new native object was produced"
                                     : "no new usable WebAssembly module was produced");
    diag.span = std::move(span);
    emit_diagnostics({diag}, options, std::cerr);
    return CliCommandResult{1, 0};
  };
  if (!loaded.host_cxx_sources.empty() || !loaded.native_inputs.empty())
    return fail(native ? "NBL-BE-X86" : "NBL-BE-WASM",
                "host_cxx and native inputs require a hosted target");
  if (native) {
    nebula::codegen::FreestandingEmitOptions target;
    target.target = options.target;
    target.panic_policy = options.panic_policy;
    if (!loaded.project_name.empty())
      target.root_package = loaded.project_name;
    const auto object = nebula::codegen::x86_64::emit(program, owners, target);
    if (!object.diagnostics.empty()) {
      emit_diagnostics(object.diagnostics, options, std::cerr);
      return {1, 0};
    }
    const auto audit = nebula::cli::inspect_freestanding_elf64_x86_64(object.bytes, object.exports);
    if (!audit.ok())
      return fail("NBL-BE-X86", audit.reason + ": " + audit.detail);
    const std::string_view bytes(reinterpret_cast<const char *>(object.bytes.data()),
                                 object.bytes.size());
    std::string detail;
    if (!publish(output, bytes, true, detail))
      return fail("NBL-CLI-X86-OUTPUT", detail);
    std::cerr << "wrote native object: " << quote_cli_log_value(output.generic_string()) << "\n";
    return {0, 0};
  }
  const auto result = wasm::emit(program, owners, loaded.project_name);
  if (const auto *rejected = std::get_if<wasm::Rejection>(&result))
    return fail("NBL-BE-WASM", rejected->message, rejected->span);
  std::string detail;
  if (!publish(output, std::get<std::string>(result), false, detail))
    return fail("NBL-CLI-WASM-OUTPUT", detail);
  std::cerr << "wrote module: " << quote_cli_log_value(output.generic_string()) << "\n";
  return {0, 0};
}
