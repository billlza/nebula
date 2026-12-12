#include "hosted_tool_batch.hpp"

#include "host_process.hpp"

#include <ostream>
#include <utility>

namespace nebula::cli {
namespace detail {

std::optional<std::uint32_t>
remaining_hosted_tool_batch_timeout(std::uint32_t total_milliseconds,
                                    std::uint64_t elapsed_milliseconds) {
  if (total_milliseconds == 0U || elapsed_milliseconds >= total_milliseconds)
    return std::nullopt;
  return total_milliseconds - static_cast<std::uint32_t>(elapsed_milliseconds);
}

HostedToolBatchExecution classify_hosted_tool_batch_execution(
  int exit_code, bool timed_out, std::string execution_error, std::string_view activity,
  std::uint32_t total_milliseconds) {
  if (!execution_error.empty()) {
    return {exit_code, HostedToolBatchExecutionKind::InfrastructureFailed,
            std::move(execution_error)};
  }
  if (timed_out) {
    return {exit_code, HostedToolBatchExecutionKind::TimedOut,
            std::string(activity) + " timed out within its " +
              std::to_string(total_milliseconds) +
              "ms aggregate operation budget after confirmed containment cleanup"};
  }
  if (exit_code != 0) {
    return {exit_code, HostedToolBatchExecutionKind::ChildFailed,
            std::string(activity) + " child selected exit status " + std::to_string(exit_code)};
  }
  return {0, HostedToolBatchExecutionKind::Succeeded, {}};
}

HostedToolBatchCompletion classify_hosted_tool_batch_completion(int operation_exit,
                                                                bool toolchain_unchanged,
                                                                std::string toolchain_detail) {
  if (toolchain_unchanged)
    return {operation_exit, true, false, {}};
  if (toolchain_detail.empty())
    toolchain_detail = "toolchain identity changed without a diagnostic";
  return {125, false, false, std::move(toolchain_detail)};
}

} // namespace detail

HostedToolBatchDeadline::HostedToolBatchDeadline(std::uint32_t total_milliseconds)
    : total_milliseconds_(total_milliseconds), started_(Clock::now()) {}

std::optional<std::uint32_t> HostedToolBatchDeadline::remaining_milliseconds() const {
  const auto elapsed = Clock::now() - started_;
  const auto elapsed_milliseconds =
    elapsed <= Clock::duration::zero()
      ? std::uint64_t{0U}
      : static_cast<std::uint64_t>(
          std::chrono::duration_cast<std::chrono::milliseconds>(elapsed).count());
  return detail::remaining_hosted_tool_batch_timeout(total_milliseconds_, elapsed_milliseconds);
}

HostedToolBatchCompletion complete_hosted_tool_batch(const ResolvedHostedToolchain &toolchain,
                                                     int operation_exit) {
  std::string toolchain_detail;
  const bool toolchain_unchanged = toolchain.revalidate(toolchain_detail);
  return detail::classify_hosted_tool_batch_completion(operation_exit, toolchain_unchanged,
                                                       std::move(toolchain_detail));
}

HostedToolBatchCompletion complete_hosted_tool_batch(const ResolvedHostedToolchain &toolchain,
                                                     const HostedToolBatchDeadline &deadline,
                                                     int operation_exit) {
  const bool budget_exhausted =
    operation_exit == 0 && !deadline.remaining_milliseconds().has_value();
  HostedToolBatchCompletion completion =
    complete_hosted_tool_batch(toolchain, budget_exhausted ? 124 : operation_exit);
  completion.operation_budget_exhausted = budget_exhausted;
  return completion;
}

HostedToolBatchExecution execute_hosted_tool_batch_child(
  const ResolvedHostedToolchain &toolchain, const HostedToolBatchDeadline &deadline,
  const std::filesystem::path &execution_path, const std::vector<std::string> &arguments,
  std::string_view activity) {
  const std::optional<std::uint32_t> remaining = deadline.remaining_milliseconds();
  if (!remaining.has_value()) {
    return {124, HostedToolBatchExecutionKind::BudgetExhausted,
            std::string(activity) + " exhausted its " +
              std::to_string(deadline.total_milliseconds()) +
              "ms aggregate operation budget before child launch"};
  }
  const HostProcessResult process = toolchain.execute(execution_path, arguments, *remaining);
  std::string execution_error;
  const int exit_code = host_process_compatible_exit_code(process, execution_error);
  return detail::classify_hosted_tool_batch_execution(
    exit_code, process.timed_out, std::move(execution_error), activity,
    deadline.total_milliseconds());
}

void emit_hosted_tool_batch_execution(std::ostream &stream,
                                      const HostedToolBatchExecution &execution) {
  switch (execution.kind) {
  case HostedToolBatchExecutionKind::Succeeded:
    return;
  case HostedToolBatchExecutionKind::BudgetExhausted:
  case HostedToolBatchExecutionKind::TimedOut:
    stream << "[cmd] timeout: " << execution.detail << '\n';
    return;
  case HostedToolBatchExecutionKind::ChildFailed:
    stream << "[cmd] " << execution.detail << '\n';
    return;
  case HostedToolBatchExecutionKind::InfrastructureFailed:
    stream << "[cmd] infrastructure failure: " << execution.detail << '\n';
    return;
  }
}

void emit_hosted_tool_batch_completion(std::ostream &stream,
                                       const HostedToolBatchCompletion &completion,
                                       std::string_view activity) {
  if (completion.operation_budget_exhausted) {
    stream << "[cmd] timeout: " << activity << " exhausted its aggregate operation budget\n";
  }
  emit_hosted_tool_batch_drift(stream, completion);
}

std::string describe_hosted_tool_batch_drift(const HostedToolBatchCompletion &completion,
                                             std::string_view activity,
                                             std::string operation_detail) {
  std::string detail = "hosted toolchain changed during ";
  detail += activity;
  detail += ": ";
  detail += completion.toolchain_detail;
  if (!operation_detail.empty()) {
    detail += "; ";
    detail += activity;
    detail += " also failed: ";
    detail += operation_detail;
  }
  return detail;
}

void emit_hosted_tool_batch_drift(std::ostream &stream,
                                  const HostedToolBatchCompletion &completion) {
  if (!completion.toolchain_unchanged) {
    stream << "[cmd] infrastructure failure: hosted toolchain changed: "
           << completion.toolchain_detail << '\n';
  }
}

} // namespace nebula::cli
