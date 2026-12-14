#pragma once

#include "build_types.hpp"
#include "hosted_toolchain.hpp"

#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <iosfwd>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace nebula::cli {

inline constexpr std::uint32_t kDefaultHostedToolBatchTimeoutMilliseconds =
  5U * 60U * 1000U;

struct HostedToolBatchCompletion {
  int exit_code = 125;
  bool toolchain_unchanged = false;
  bool operation_budget_exhausted = false;
  std::string toolchain_detail;
};

enum class HostedToolBatchExecutionKind {
  Succeeded,
  BudgetExhausted,
  Cancelled,
  TimedOut,
  ChildFailed,
  InfrastructureFailed,
};

struct HostedToolBatchExecution {
  int exit_code = 125;
  HostedToolBatchExecutionKind kind = HostedToolBatchExecutionKind::InfrastructureFailed;
  std::string detail;

  [[nodiscard]] bool ok() const noexcept {
    return exit_code == 0 && kind == HostedToolBatchExecutionKind::Succeeded && detail.empty();
  }
};

struct HostedCompileCommand {
  NativeSourceLanguage language;
  std::vector<std::string> arguments;
};

namespace detail {

// An empty permutation means the commands already have the desired order.
[[nodiscard]] std::vector<std::size_t> parallel_compile_order(
  const std::vector<HostedCompileCommand> &commands);

[[nodiscard]] std::optional<std::size_t> hosted_compile_jobs(const char *configured,
                                                              unsigned hardware_threads);

[[nodiscard]] std::optional<std::uint32_t>
remaining_hosted_tool_batch_timeout(std::uint32_t total_milliseconds,
                                    std::uint64_t elapsed_milliseconds);

[[nodiscard]] HostedToolBatchExecution classify_hosted_tool_batch_execution(
  int exit_code, bool timed_out, std::string execution_error, std::string_view activity,
  std::uint32_t total_milliseconds);

[[nodiscard]] HostedToolBatchCompletion
classify_hosted_tool_batch_completion(int operation_exit, bool toolchain_unchanged,
                                      std::string toolchain_detail);

} // namespace detail

// One monotonic operation budget shared by every child tool in a hosted
// dependency or compilation batch. Cleanup and the mandatory final toolchain
// revalidation still run after the budget is exhausted.
class HostedToolBatchDeadline final {
public:
  explicit HostedToolBatchDeadline(std::uint32_t total_milliseconds);

  [[nodiscard]] std::optional<std::uint32_t> remaining_milliseconds() const;
  [[nodiscard]] std::uint32_t total_milliseconds() const noexcept {
    return total_milliseconds_;
  }

private:
  using Clock = std::chrono::steady_clock;

  std::uint32_t total_milliseconds_ = 0U;
  Clock::time_point started_;
};

// Revalidates the complete resolved toolchain at a bounded batch exit. A
// persistent identity drift is an infrastructure failure even when a child
// process already reported a different failure.
[[nodiscard]] HostedToolBatchCompletion
complete_hosted_tool_batch(const ResolvedHostedToolchain &toolchain, int operation_exit);

[[nodiscard]] HostedToolBatchCompletion
complete_hosted_tool_batch(const ResolvedHostedToolchain &toolchain,
                           const HostedToolBatchDeadline &deadline, int operation_exit);

[[nodiscard]] HostedToolBatchExecution execute_hosted_tool_batch_child(
  const ResolvedHostedToolchain &toolchain, const HostedToolBatchDeadline &deadline,
  const std::filesystem::path &execution_path, const std::vector<std::string> &arguments,
  std::string_view activity, const std::atomic_bool *cancellation = nullptr);

// Stops scheduling work on failure, cancels running siblings, and joins all
// workers before the caller can inspect depfiles, link or remove the workspace.
[[nodiscard]] int execute_hosted_compile_batch(
  const ResolvedHostedToolchain &toolchain, const HostedToolBatchDeadline &deadline,
  const std::vector<HostedCompileCommand> &commands, std::ostream &diagnostics);

void emit_hosted_tool_batch_execution(std::ostream &stream,
                                      const HostedToolBatchExecution &execution);

void emit_hosted_tool_batch_completion(std::ostream &stream,
                                       const HostedToolBatchCompletion &completion,
                                       std::string_view activity);

[[nodiscard]] std::string
describe_hosted_tool_batch_drift(const HostedToolBatchCompletion &completion,
                                 std::string_view activity, std::string operation_detail = {});

void emit_hosted_tool_batch_drift(std::ostream &stream,
                                  const HostedToolBatchCompletion &completion);

} // namespace nebula::cli
