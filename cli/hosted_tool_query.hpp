#pragma once

#include "host_process.hpp"

#include <filesystem>
#include <initializer_list>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace nebula::cli::hosted {

struct CompilerDriver {
  std::string argv0;
  std::string target_triple;
  std::optional<std::string> darwin_arch;

  // All compiler probes and executions share this prefix. The archiver
  // has a separate executable and never receives compiler target flags.
  [[nodiscard]] std::vector<std::string> command(std::span<const std::string> options) const;
  [[nodiscard]] std::vector<std::string> command(std::initializer_list<std::string> options) const {
    return command(std::span<const std::string>(options.begin(), options.size()));
  }
};

[[nodiscard]] std::optional<CompilerDriver>
resolve_compiler_driver(const std::filesystem::path &compiler, const std::string &argv0,
                        const std::vector<HostEnvironmentOverride> &environment,
                        bool has_native_sources, std::string &detail,
                        CompilerTerminationSignalScope *termination_signals);

struct ToolQueryResult {
  std::optional<std::string> value;
  std::string stdout_data;
  std::string stderr_data;
  std::string detail;
};

[[nodiscard]] std::string trim_ascii_whitespace(std::string value);

[[nodiscard]] ToolQueryResult
run_bounded_tool_query(const std::filesystem::path &execution_path,
                       std::vector<std::string> arguments, std::string_view purpose,
                       const std::vector<HostEnvironmentOverride> &environment,
                       bool allow_empty_output = false,
                       CompilerTerminationSignalScope *termination_signals = nullptr);

} // namespace nebula::cli::hosted
