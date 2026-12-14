#include "cli/project_git_dependencies_internal.hpp"

#include "cli/host_process.hpp"
#include "cli/tool_lookup.hpp"

#include <cctype>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nebula::cli::project_detail {
namespace {

using nebula::frontend::DiagnosticRisk;
using nebula::frontend::Severity;

std::string trim_command_output(std::string_view text) {
  std::size_t start = 0;
  while (start < text.size() && std::isspace(static_cast<unsigned char>(text[start]))) {
    ++start;
  }
  std::size_t end = text.size();
  while (end > start && std::isspace(static_cast<unsigned char>(text[end - 1]))) {
    --end;
  }
  return std::string(text.substr(start, end - start));
}

std::optional<std::string> capture_command_output(const std::vector<std::string> &arguments,
                                                  std::string &failure) {
  failure.clear();
  if (arguments.empty()) {
    failure = "host command request was empty";
    return std::nullopt;
  }
  const std::optional<std::filesystem::path> executable =
    find_executable_on_path(arguments.front());
  if (!executable.has_value()) {
    failure = "host command executable is unavailable";
    return std::nullopt;
  }

  constexpr std::size_t kGitCaptureLimitBytes = 1024U * 1024U;
  constexpr std::uint32_t kGitCommandTimeoutMilliseconds = 120U * 1000U;
  HostProcessRequest request;
  request.executable_path = *executable;
  request.arguments = arguments;
  request.stdout_mode = HostProcessStreamMode::Capture;
  request.stderr_mode = HostProcessStreamMode::Capture;
  request.max_stdout_bytes = kGitCaptureLimitBytes;
  request.max_stderr_bytes = kGitCaptureLimitBytes;
  request.timeout_milliseconds = kGitCommandTimeoutMilliseconds;
  request.environment_overrides.push_back({"GIT_TERMINAL_PROMPT", "0"});
  const HostProcessResult result = run_host_process(request);
  if (result.timed_out) {
    failure = "host command timed out after 120 seconds";
    if (!result.infrastructure_error.empty()) {
      failure += ": " + result.infrastructure_error;
    }
    return std::nullopt;
  }
  std::string exit_error;
  const int exit_code = host_process_compatible_exit_code(result, exit_error);
  if (!exit_error.empty()) {
    failure = std::move(exit_error);
    return std::nullopt;
  }
  if (exit_code != 0) {
    failure = "host command exited with status " + std::to_string(exit_code);
    const std::string stderr_text = trim_command_output(result.stderr_data);
    if (!stderr_text.empty()) {
      failure += ": " + stderr_text;
    }
    return std::nullopt;
  }
  return trim_command_output(result.stdout_data);
}

bool preflight_git_dependency_environment_impl(
  const ::ManifestDependency &dependency, std::vector<nebula::frontend::Diagnostic> &diagnostics,
  nebula::frontend::DiagnosticStage stage, bool require_remote_probe,
  std::string_view command_hint) {
  const std::string command_text =
    command_hint.empty() ? std::string("fetch/update") : std::string(command_hint);
  if (!find_executable_on_path("git").has_value()) {
    diagnostics.push_back(
      ::make_cli_diag(Severity::Error, "NBL-CLI-DEP-GIT-TOOL",
                      "git dependency support requires `git` on PATH", stage, DiagnosticRisk::High,
                      "nebula resolves git dependencies by invoking the host git executable",
                      "git dependencies cannot be fetched, updated, or pinned",
                      {"install git and retry nebula " + command_text,
                       "or replace the git dependency with a path/version source"}));
    return false;
  }

  if (!require_remote_probe) {
    return true;
  }
  std::string remote_probe_failure;
  if (!capture_command_output({"git", "-c", "credential.interactive=never", "-c", "core.askPass=",
                               "ls-remote", "--symref", "--", dependency.git, "HEAD"},
                              remote_probe_failure)
         .has_value()) {
    diagnostics.push_back(::make_cli_diag(
      Severity::Error, "NBL-CLI-DEP-GIT-REMOTE",
      "failed to reach git dependency source before checkout: " + dependency.git, stage,
      DiagnosticRisk::High,
      "git ls-remote could not query the dependency source: " + remote_probe_failure,
      "dependency resolution cannot continue until the source is reachable",
      {"check network/auth access to the git remote before nebula " + command_text,
       "verify the git URL/path exists", "or remove the git dependency"}));
    return false;
  }
  return true;
}

std::optional<::ManifestDependency>
locked_git_dependency_from_package(const ::LockedPackage &package) {
  ::ManifestDependency dependency;
  dependency.alias = package.name;
  dependency.kind = ::ManifestDependencyKind::Git;
  if (!package.git_url.empty()) {
    dependency.git = package.git_url;
    dependency.rev =
      package.resolved_rev.empty() ? package.git_requested_rev : package.resolved_rev;
  } else {
    if (package.source_kind != "git" || package.source_hint.empty()) {
      return std::nullopt;
    }
    const std::size_t separator = package.source_hint.rfind('#');
    if (separator == std::string::npos || separator == 0 ||
        separator + 1 >= package.source_hint.size()) {
      return std::nullopt;
    }
    dependency.git = package.source_hint.substr(0, separator);
    dependency.rev = package.resolved_rev.empty() ? package.source_hint.substr(separator + 1)
                                                  : package.resolved_rev;
  }
  if (dependency.git.empty() || dependency.rev.empty()) {
    return std::nullopt;
  }
  return dependency;
}

} // namespace

bool validate_git_manifest_value(std::string_view value, std::string_view role, bool allow_empty,
                                 std::string &detail) {
  detail.clear();
  if (value.empty()) {
    if (allow_empty) {
      return true;
    }
    detail = std::string(role) + " must not be empty";
    return false;
  }
  if (value.size() > 4096U) {
    detail = std::string(role) + " exceeds 4096 bytes";
    return false;
  }
  if (value.front() == '-') {
    detail = std::string(role) + " must not begin with an option prefix";
    return false;
  }
  const std::size_t scheme = value.find("://");
  if (scheme != std::string_view::npos) {
    const std::size_t authority_start = scheme + 3U;
    const std::size_t authority_end = value.find('/', authority_start);
    const std::string_view authority = value.substr(
      authority_start, authority_end == std::string_view::npos ? std::string_view::npos
                                                               : authority_end - authority_start);
    if (authority.find('@') != std::string_view::npos) {
      detail =
        std::string(role) + " must not embed URL userinfo; use a configured git credential helper";
      return false;
    }
  }
  for (const unsigned char byte : value) {
    if (byte == 0U || byte < 0x20U || byte == 0x7fU) {
      detail = std::string(role) + " contains a control byte";
      return false;
    }
  }
  return true;
}

std::optional<std::string> git_head_revision(const std::filesystem::path &repository_root,
                                             std::string &failure) {
  return capture_command_output(
    {"git", "-C", repository_root.string(), "rev-parse", "--verify", "HEAD"}, failure);
}

std::filesystem::path lockfile_cache_root(const std::filesystem::path &manifest_path) {
  return manifest_path.parent_path() / ".nebula";
}

bool ensure_git_checkout(const ::ManifestDependency &dependency,
                         const std::filesystem::path &checkout_root,
                         std::vector<nebula::frontend::Diagnostic> &diagnostics,
                         nebula::frontend::DiagnosticStage stage, bool refresh) {
  const std::filesystem::path git_directory = checkout_root / ".git";
  if (!preflight_git_dependency_environment_impl(dependency, diagnostics, stage,
                                                 !std::filesystem::exists(git_directory) || refresh,
                                                 "fetch/update")) {
    return false;
  }
  if (!std::filesystem::exists(git_directory)) {
    std::filesystem::create_directories(checkout_root.parent_path());
    std::string command_failure;
    if (!capture_command_output({"git", "-c", "credential.interactive=never", "-c", "core.askPass=",
                                 "clone", "--", dependency.git, checkout_root.string()},
                                command_failure)
           .has_value()) {
      diagnostics.push_back(::make_cli_diag(
        Severity::Error, "NBL-CLI-DEP-GIT-CLONE",
        "failed to clone git dependency: " + dependency.git, stage, DiagnosticRisk::High,
        "git clone did not complete successfully: " + command_failure,
        "dependency source is unavailable",
        {"run nebula fetch again after fixing network/auth", "or remove the git dependency"}));
      return false;
    }
  } else if (refresh) {
    std::string command_failure;
    if (!capture_command_output({"git", "-c", "credential.interactive=never", "-c",
                                 "core.askPass=", "-C", checkout_root.string(), "fetch", "--all",
                                 "--tags", "--force"},
                                command_failure)
           .has_value()) {
      diagnostics.push_back(::make_cli_diag(
        Severity::Error, "NBL-CLI-DEP-GIT-FETCH",
        "failed to refresh git dependency: " + dependency.git, stage, DiagnosticRisk::High,
        "git fetch did not complete successfully: " + command_failure,
        "dependency revision may be stale", {"run nebula update again after fixing network/auth"}));
      return false;
    }
  }

  if (!dependency.rev.empty()) {
    std::string command_failure;
    if (!capture_command_output({"git", "-c", "credential.interactive=never", "-c",
                                 "core.askPass=", "-C", checkout_root.string(), "checkout",
                                 "--force", "--detach", dependency.rev, "--"},
                                command_failure)
           .has_value()) {
      diagnostics.push_back(::make_cli_diag(
        Severity::Error, "NBL-CLI-DEP-GIT-REV",
        "failed to checkout git dependency revision: " + dependency.rev, stage,
        DiagnosticRisk::High, "requested git revision was not available: " + command_failure,
        "dependency source cannot be pinned",
        {"verify rev/tag/branch exists", "or refresh with nebula update"}));
      return false;
    }
  }

  return true;
}

bool restore_missing_locked_git_checkouts(::ProjectLock &lock,
                                          std::vector<nebula::frontend::Diagnostic> &diagnostics,
                                          nebula::frontend::DiagnosticStage stage) {
  for (::LockedPackage &package : lock.packages) {
    if (package.source_kind != "git") {
      continue;
    }
    if (!package.manifest_path.empty() && std::filesystem::exists(package.manifest_path)) {
      continue;
    }

    const std::optional<::ManifestDependency> dependency =
      locked_git_dependency_from_package(package);
    if (!dependency.has_value()) {
      diagnostics.push_back(::make_cli_diag(
        Severity::Error, "NBL-CLI-LOCK-GIT-SOURCE",
        "git-locked package has invalid source_hint/revision: " + package.name, stage,
        DiagnosticRisk::High, "nebula.lock cannot reconstruct the pinned git dependency checkout",
        "dependency graph is no longer reproducible from the lockfile alone",
        {"re-run nebula update to regenerate nebula.lock"}));
      return false;
    }

    if (!ensure_git_checkout(*dependency, package.root, diagnostics, stage, false)) {
      return false;
    }
  }
  return true;
}

} // namespace nebula::cli::project_detail

bool preflight_git_dependency_environment(const ManifestDependency &dependency,
                                          std::vector<nebula::frontend::Diagnostic> &diagnostics,
                                          nebula::frontend::DiagnosticStage stage,
                                          bool require_remote_probe,
                                          std::string_view command_hint) {
  return nebula::cli::project_detail::preflight_git_dependency_environment_impl(
    dependency, diagnostics, stage, require_remote_probe, command_hint);
}
