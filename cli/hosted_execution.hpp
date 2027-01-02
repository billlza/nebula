#pragma once

#include "cli/cli_shared.hpp"
#include "cli/termination_signal.hpp"
#include "cli/verified_executable_lease.hpp"

#include <cerrno>
#include <cstring>
#include <iostream>
#if !defined(_WIN32)
#include <signal.h>
#include <unistd.h>
#endif

namespace {

static int emit_executable_lease_error(const nebula::cli::VerifiedExecutableLeaseError &error,
                                       const fs::path &public_artifact, const CliOptions &opt,
                                       nebula::frontend::DiagnosticStage stage) {
  using ErrorCode = nebula::cli::VerifiedExecutableLeaseErrorCode;
  std::string code = "NBL-CLI-EXEC-LEASE-INFRA";
  std::string message = "verified executable lease failed";
  int exit_code = 125;
  switch (error.code) {
  case ErrorCode::None:
    return 0;
  case ErrorCode::InvalidPath:
  case ErrorCode::UnsafePath:
    code = "NBL-CLI-EXEC-LEASE-PATH";
    message = "executable path cannot be safely leased";
    exit_code = 1;
    break;
  case ErrorCode::TooLarge:
    code = "NBL-CLI-EXEC-LEASE-SIZE";
    message = "executable exceeds the verified lease bound";
    exit_code = 1;
    break;
  case ErrorCode::ContentMismatch:
  case ErrorCode::ConcurrentModification:
    code = "NBL-CLI-EXEC-LEASE-CONCURRENT";
    message = "executable changed while its execution lease was acquired";
    exit_code = 1;
    break;
  case ErrorCode::Io:
  case ErrorCode::InvalidState:
  case ErrorCode::CleanupIncomplete:
    break;
  }
  const fs::path detail_path = error.path.empty() ? public_artifact : error.path;
  auto diagnostic =
    make_cli_diag(nebula::frontend::Severity::Error, std::move(code), std::move(message), stage,
                  nebula::frontend::DiagnosticRisk::Critical,
                  error.operation + (error.detail.empty() ? std::string{} : ": " + error.detail) +
                    "; path: " + detail_path.string(),
                  "Nebula did not execute an unverified public pathname",
                  {"remove conflicting private .nebula-exec files only after verifying ownership",
                   "retry from a private, owner-controlled output directory"});
  emit_diagnostics({diagnostic}, opt, std::cerr);
  return exit_code;
}

static int cleanup_executable_lease(nebula::cli::VerifiedExecutableLease &lease, int primary_exit,
                                    const fs::path &public_artifact, const CliOptions &opt,
                                    nebula::frontend::DiagnosticStage stage) {
  const nebula::cli::VerifiedExecutableLeaseResult cleaned = lease.cleanup();
  if (cleaned.ok())
    return primary_exit;
  (void)emit_executable_lease_error(cleaned.error, public_artifact, opt, stage);
  return 125;
}

static bool arm_hosted_termination_boundary(CompilerTerminationSignalScope &signals,
                                            const CliOptions &opt,
                                            nebula::frontend::DiagnosticStage stage) {
#if defined(_WIN32)
  (void)signals;
  (void)opt;
  (void)stage;
  return true;
#else
  std::string detail;
  if (signals.arm(detail))
    return true;
  auto diagnostic =
    make_cli_diag(nebula::frontend::Severity::Error, "NBL-CLI-HOSTED-SIGNAL",
                  "failed to establish the hosted process termination boundary", stage,
                  nebula::frontend::DiagnosticRisk::Critical, detail,
                  "Nebula cannot guarantee process-group cleanup before caller signal redelivery",
                  {"retry from a single-threaded Nebula build process"});
  emit_diagnostics({diagnostic}, opt, std::cerr);
  return false;
#endif
}

struct HostedTerminationHandoff {
  int exit_code = 0;
  int interrupted_signal = 0;
};

static HostedTerminationHandoff
restore_hosted_termination_boundary(CompilerTerminationSignalScope &signals, bool cleanup_complete,
                                    const CliOptions &opt,
                                    nebula::frontend::DiagnosticStage stage) {
#if defined(_WIN32)
  (void)signals;
  (void)opt;
  (void)stage;
  return {cleanup_complete ? 0 : 125, 0};
#else
  if (!cleanup_complete)
    signals.suppress_emergency_redelivery();
  int restored_signal = 0;
  std::string detail;
  if (!signals.restore(restored_signal, detail)) {
    auto diagnostic = make_cli_diag(
      nebula::frontend::Severity::Error, "NBL-CLI-HOSTED-SIGNAL",
      "failed to restore the hosted termination boundary", stage,
      nebula::frontend::DiagnosticRisk::Critical, detail,
      cleanup_complete
        ? "artifact cleanup completed, but caller signal state could not be confirmed"
        : "signal redelivery remains suppressed because artifact cleanup was incomplete",
      {"retry the command in a fresh process"});
    emit_diagnostics({diagnostic}, opt, std::cerr);
    return {125, 0};
  }
  if (!cleanup_complete)
    return {125, 0};
  if (restored_signal == 0)
    return {};
  return {128 + restored_signal, restored_signal};
#endif
}

static int finish_hosted_run_termination_handoff(const HostedTerminationHandoff &handoff,
                                                 const CliOptions &opt,
                                                 nebula::frontend::DiagnosticStage stage) {
#if defined(_WIN32)
  (void)opt;
  (void)stage;
  return handoff.exit_code;
#else
  if (handoff.interrupted_signal == 0)
    return handoff.exit_code;
  if (::kill(::getpid(), handoff.interrupted_signal) == 0)
    return 128 + handoff.interrupted_signal;
  auto diagnostic = make_cli_diag(
    nebula::frontend::Severity::Error, "NBL-CLI-HOSTED-SIGNAL",
    "failed to redeliver caller termination signal", stage,
    nebula::frontend::DiagnosticRisk::Critical,
    std::string("signal redelivery failed: ") + std::strerror(errno),
    "the hosted transaction is closed, but caller termination semantics were not preserved", {});
  emit_diagnostics({diagnostic}, opt, std::cerr);
  return 125;
#endif
}

static int execute_verified_executable(nebula::cli::VerifiedExecutableLease &lease,
                                       const std::vector<std::string> &arguments,
                                       const fs::path &public_artifact, const CliOptions &opt,
                                       nebula::frontend::DiagnosticStage stage) {
  const bool required = opt.run_cache == RunCacheMode::Required;
  std::cerr << (required ? "[cmd] preparing verified host process with "
                         : "[cmd] launching verified host process with ")
            << arguments.size() << " arguments\n";
  const bool bounded = opt.run_timeout_ms > 0;
  CompilerTerminationSignalScope signals;
  if (bounded && !arm_hosted_termination_boundary(signals, opt, stage))
    return cleanup_executable_lease(lease, 125, public_artifact, opt, stage);

  nebula::cli::HostProcessRequest request;
  request.arguments = arguments;
  request.timeout_milliseconds = static_cast<std::uint32_t>(opt.run_timeout_ms);
  if (bounded) {
    // A separate group cannot use the CLI's controlling terminal as a
    // foreground reader. Give unattended runs a deterministic EOF.
    request.stdin_mode = nebula::cli::HostProcessInputMode::Discard;
#if !defined(_WIN32)
    request.termination_signals = &signals;
    if (signals.intercepted_signal() != 0) {
      const bool cleaned = cleanup_executable_lease(lease, 0, public_artifact, opt, stage) == 0;
      const auto handoff = restore_hosted_termination_boundary(signals, cleaned, opt, stage);
      return finish_hosted_run_termination_handoff(handoff, opt, stage);
    }
#endif
  }
  bool cache_cleanup = true;
  const auto process = [&] {
#if defined(__APPLE__)
    if (!opt.no_build || !bounded || opt.run_cache == RunCacheMode::Disabled)
      return lease.execute_request(std::move(request));
    nebula::cli::RunCacheStatus status{.automatic = !required};
    auto result = lease.execute_cached_request(std::move(request), status);
    cache_cleanup = status.cleanup_complete;
    std::cerr << (required ? "[run-cache] " : "[cmd] snapshot ") << status.event << "\n";
    return result;
#else
    if (!required)
      return lease.execute_request(std::move(request));
    nebula::cli::HostProcessResult result;
    result.infrastructure_error = "--run-cache is only supported on macOS";
    return result;
#endif
  }();
  std::string process_error;
  int exit_code = nebula::cli::host_process_compatible_exit_code(process, process_error);
  if (!process_error.empty()) {
    auto diagnostic = make_cli_diag(
      nebula::frontend::Severity::Error, "NBL-CLI-EXEC-PROCESS",
      "verified host process could not complete", stage, nebula::frontend::DiagnosticRisk::Critical,
      process_error, "the executable lease was not reported as a successful invocation",
      {"inspect host process permissions and platform execution policy"});
    emit_diagnostics({diagnostic}, opt, std::cerr);
    exit_code = 125;
  } else if (process.timed_out) {
    std::cerr << "[cmd] run timeout after " << opt.run_timeout_ms
              << " ms, process group cleanup confirmed\n";
  } else if (exit_code != 0) {
    std::cerr << "[cmd] exit=" << exit_code << "\n";
  }
  const bool cleaned =
    cleanup_executable_lease(lease, 0, public_artifact, opt, stage) == 0 && cache_cleanup;
  if (bounded) {
    const bool contained = !process.started ||
      process.containment == nebula::cli::HostProcessContainment::Confirmed;
    const auto handoff = restore_hosted_termination_boundary(signals, cleaned && contained, opt, stage);
    if (handoff.exit_code != 0)
      return finish_hosted_run_termination_handoff(handoff, opt, stage);
  }
  return cleaned ? exit_code : 125;
}

} // namespace
