#include "cli/build_wasm.hpp"

#include "cli/artifact_digest.hpp"
#include "cli/atomic_file.hpp"
#include "cli/log_value.hpp"
#include "cli/path_security.hpp"
#include "cli/staged_file.hpp"
#include "codegen/wasm_backend.hpp"

#include <algorithm>
#include <iostream>

namespace {
namespace wasm = nebula::codegen::wasm;

// Only replace an existing standalone module. Never truncate the source,
// follow an output symlink, or use the hosted executable metadata/cache.
bool publish_module(const fs::path &path, std::string_view bytes, std::string &detail) {
  using namespace nebula::cli;
  if (path.extension() != ".wasm") {
    detail = "the output path must end in .wasm";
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
  const auto prior = read_stable_file_prefix(dest, wasm::max_bytes, wasm::max_bytes);
  if (!prior.ok()) {
    if (prior.error == FileDigestErrorCode::Missing)
      return replace_file_atomically(dest, bytes, detail);
    detail = prior.detail;
    return false;
  }
  const auto &old = prior.value->bytes;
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

CliCommandResult build_wasm(const LoadedCompileInput &loaded, const nebula::nir::Program &program,
                            const nebula::passes::RepOwnerResult &owners, const fs::path &output,
                            const CliOptions &options) {
  using namespace nebula::frontend;
  const auto fail = [&](const char *code, std::string detail, Span span = {}) {
    auto diag = make_cli_diag(Severity::Error, code, "WebAssembly build failed",
                              DiagnosticStage::Build, DiagnosticRisk::High, std::move(detail),
                              "no new usable WebAssembly module was produced");
    diag.span = std::move(span);
    emit_diagnostics({diag}, options, std::cerr);
    return CliCommandResult{1, 0};
  };
  if (!loaded.host_cxx_sources.empty() || !loaded.native_inputs.empty())
    return fail("NBL-BE-WASM", "host_cxx and native inputs require a hosted target");
  const auto result = wasm::emit(program, owners, loaded.project_name);
  if (const auto *rejected = std::get_if<wasm::Rejection>(&result))
    return fail("NBL-BE-WASM", rejected->message, rejected->span);
  std::string detail;
  if (!publish_module(output, std::get<std::string>(result), detail))
    return fail("NBL-CLI-WASM-OUTPUT", detail);
  std::cerr << "wrote module: " << quote_cli_log_value(output.generic_string()) << "\n";
  return {0, 0};
}
