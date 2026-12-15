#include "cli/hosted_tool_query.hpp"

#include "cli/host_architecture.hpp"
#include "cli/termination_signal.hpp"

#include <algorithm>
#include <cstdint>
#include <utility>

namespace nebula::cli::hosted {
namespace {

constexpr std::uint32_t kToolQueryTimeoutMilliseconds = 5000U;
constexpr std::size_t kToolQueryStreamLimitBytes = 64U * 1024U;

#if defined(__APPLE__)
std::string_view darwin_architecture(std::string_view triple) {
  const auto split = triple.find('-');
  if (split == std::string_view::npos)
    return {};
  const auto platform = triple.substr(split);
  if (!platform.starts_with("-apple-darwin") && !platform.starts_with("-apple-macosx"))
    return {};
  return native_architecture(triple.substr(0, split));
}
#endif

} // namespace

std::string trim_ascii_whitespace(std::string value) {
  const auto is_space = [](unsigned char byte) {
    return byte == static_cast<unsigned char>(' ') || byte == static_cast<unsigned char>('\t') ||
           byte == static_cast<unsigned char>('\r') || byte == static_cast<unsigned char>('\n') ||
           byte == static_cast<unsigned char>('\f') || byte == static_cast<unsigned char>('\v');
  };
  const auto first = std::find_if_not(value.begin(), value.end(), [&](char byte) {
    return is_space(static_cast<unsigned char>(byte));
  });
  const auto last = std::find_if_not(value.rbegin(), value.rend(), [&](char byte) {
                      return is_space(static_cast<unsigned char>(byte));
                    }).base();
  if (first >= last)
    return {};
  return std::string(first, last);
}

ToolQueryResult
run_bounded_tool_query(const std::filesystem::path &execution_path,
                       std::vector<std::string> arguments, std::string_view purpose,
                       const std::vector<HostEnvironmentOverride> &environment,
                       bool allow_empty_output,
                       CompilerTerminationSignalScope *termination_signals) {
  HostProcessRequest request;
  request.executable_path = execution_path;
  request.arguments = std::move(arguments);
  request.inherit_environment = false;
  request.environment_overrides = environment;
  request.stdin_mode = HostProcessInputMode::Discard;
  request.stdout_mode = HostProcessStreamMode::Capture;
  request.stderr_mode = HostProcessStreamMode::Capture;
  request.max_stdout_bytes = kToolQueryStreamLimitBytes;
  request.max_stderr_bytes = kToolQueryStreamLimitBytes;
  request.timeout_milliseconds = kToolQueryTimeoutMilliseconds;
  request.termination_signals = termination_signals;
  const HostProcessResult result = run_host_process(request);
  if (termination_signals != nullptr && result.parent_interruption_signal != 0 &&
      result.containment != HostProcessContainment::Confirmed) {
    termination_signals->suppress_emergency_redelivery();
  }
  if (result.timed_out) {
    ToolQueryResult query;
    query.detail =
      result.containment == HostProcessContainment::Confirmed
        ? std::string(purpose) + " timed out after confirmed containment-domain cleanup"
        : std::string(purpose) + " timed out and containment-domain cleanup could not be confirmed";
    if (!result.infrastructure_error.empty())
      query.detail += ": " + result.infrastructure_error;
    return query;
  }
  if (!result.succeeded()) {
    ToolQueryResult query;
    query.detail = std::string(purpose) + " failed";
    if (!result.infrastructure_error.empty()) {
      query.detail += ": " + result.infrastructure_error;
    } else if (result.termination_signal != 0) {
      query.detail += " with signal " + std::to_string(result.termination_signal);
    } else if (result.exited) {
      query.detail += " with exit status " + std::to_string(result.exit_code);
    } else {
      query.detail += " before a complete exit status was available";
    }
    return query;
  }
  ToolQueryResult query;
  query.stdout_data = result.stdout_data;
  query.stderr_data = result.stderr_data;
  query.value = trim_ascii_whitespace(query.stdout_data + query.stderr_data);
  if (query.value->empty() && !allow_empty_output) {
    query.value.reset();
    query.detail = std::string(purpose) + " produced no identity text";
  }
  return query;
}

std::vector<std::string> CompilerDriver::command(std::span<const std::string> options) const {
  std::vector<std::string> result;
  result.reserve(options.size() + (darwin_arch.has_value() ? 3U : 1U));
  result.push_back(argv0);
  if (darwin_arch.has_value()) {
    result.emplace_back("-arch");
    result.push_back(*darwin_arch);
  }
  result.insert(result.end(), options.begin(), options.end());
  return result;
}

std::optional<CompilerDriver>
resolve_compiler_driver(const std::filesystem::path &compiler, const std::string &argv0,
                        const std::vector<HostEnvironmentOverride> &environment,
                        bool has_native_sources, std::string &detail,
                        CompilerTerminationSignalScope *termination_signals) {
  CompilerDriver driver{argv0, {}, std::nullopt};
  const auto read_target = [&]() {
    ToolQueryResult target = run_bounded_tool_query(
      compiler, driver.command({"-dumpmachine"}), "compiler target-triple query",
      environment, false, termination_signals);
    if (!target.value.has_value()) {
      detail = std::move(target.detail);
      return false;
    }
    if (target.value->find_first_of(" \t\r\n") != std::string::npos ||
        target.value->find('\0') != std::string::npos) {
      detail = "compiler target-triple query returned malformed identity text";
      return false;
    }
    driver.target_triple = std::move(*target.value);
    return true;
  };
  if (!read_target())
    return std::nullopt;
  if (!has_native_sources)
    return driver;

#if defined(__APPLE__)
  // A translated CLI can launch a native Apple silicon driver. Project
  // source selectors use the CLI slice, so verify that ABI before probing
  // child tools or compiling even the first dependency.
  const auto default_arch = darwin_architecture(driver.target_triple);
  if (!kNativeHostArchitecture.empty() && !default_arch.empty() &&
      default_arch != kNativeHostArchitecture) {
    driver.darwin_arch = kNativeHostArchitecture;
    if (!read_target()) {
      detail = "could not select macOS host architecture " + *driver.darwin_arch + ": " + detail;
      return std::nullopt;
    }
    if (darwin_architecture(driver.target_triple) != kNativeHostArchitecture) {
      detail = "host compiler reported " + driver.target_triple + " after selecting -arch " +
               *driver.darwin_arch;
      return std::nullopt;
    }
  }
#endif
  return driver;
}

} // namespace nebula::cli::hosted
