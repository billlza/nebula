#include "cli/hosted_tool_batch.hpp"

#include "cli/host_process.hpp"

#include <algorithm>
#include <atomic>
#include <charconv>
#include <cstdlib>
#include <exception>
#include <ostream>
#include <thread>
#include <utility>

namespace nebula::cli {
namespace detail {

std::vector<std::size_t> parallel_compile_order(
  const std::vector<HostedCompileCommand> &commands) {
  // Start C++ translation units early. Otherwise a header-heavy bridge at
  // the end of a long C source list can outlive all the other workers.
  const auto is_cxx = [](const HostedCompileCommand &unit) {
    return unit.language == NativeSourceLanguage::Cxx;
  };
  if (std::is_partitioned(commands.begin(), commands.end(), is_cxx))
    return {};
  std::vector<std::size_t> order;
  order.reserve(commands.size());
  for (const bool cxx : {true, false}) {
    for (std::size_t i = 0; i < commands.size(); ++i) {
      if (is_cxx(commands[i]) == cxx)
        order.push_back(i);
    }
  }
  return order;
}

std::optional<std::size_t> hosted_compile_jobs(const char *configured, unsigned hardware_threads) {
  if (configured == nullptr)
    return std::clamp(hardware_threads, 1U, 4U);
  const std::string_view value(configured);
  unsigned count = 0;
  const auto [end, error] = std::from_chars(value.data(), value.data() + value.size(), count);
  if (error != std::errc{} || end != value.data() + value.size() || count == 0 || count > 8)
    return std::nullopt;
  return count;
}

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
  std::string_view activity, const std::atomic_bool *cancellation) {
  const std::optional<std::uint32_t> remaining = deadline.remaining_milliseconds();
  if (!remaining.has_value()) {
    return {124, HostedToolBatchExecutionKind::BudgetExhausted,
            std::string(activity) + " exhausted its " +
              std::to_string(deadline.total_milliseconds()) +
              "ms aggregate operation budget before child launch"};
  }
  const HostProcessResult process =
    toolchain.execute(execution_path, arguments, *remaining, cancellation);
  if (process.cancelled && process.infrastructure_error.empty() &&
      (!process.started || process.containment == HostProcessContainment::Confirmed)) {
    return {125, HostedToolBatchExecutionKind::Cancelled, "cancelled after a sibling failed"};
  }
  std::string execution_error;
  const int exit_code = host_process_compatible_exit_code(process, execution_error);
  return detail::classify_hosted_tool_batch_execution(
    exit_code, process.timed_out, std::move(execution_error), activity,
    deadline.total_milliseconds());
}

int execute_hosted_compile_batch(const ResolvedHostedToolchain &toolchain,
                                 const HostedToolBatchDeadline &deadline,
                                 const std::vector<HostedCompileCommand> &commands,
                                 std::ostream &diagnostics) {
  const auto configured = detail::hosted_compile_jobs(std::getenv("NEBULA_BUILD_JOBS"),
                                                       std::thread::hardware_concurrency());
  if (!configured || commands.empty()) {
    diagnostics << (commands.empty() ? "[cmd] no compilation units\n"
                                     : "[cmd] NEBULA_BUILD_JOBS must be an integer from 1 to 8\n");
    return 125;
  }
  const auto count = std::min(*configured, commands.size());
  const auto &compiler = toolchain.compiler().executable;
  if (count == 1) {
    for (const auto &command : commands) {
      const auto result =
        execute_hosted_tool_batch_child(toolchain, deadline, compiler, command.arguments,
                                        "compilation unit");
      emit_hosted_tool_batch_execution(diagnostics, result);
      if (!result.ok())
        return result.exit_code;
    }
    return 0;
  }

  // Each slot has a single writer. Only the caller reads it, after joining.
  // The toolchain, execution environment and aggregate deadline are immutable.
  struct Slot {
    std::optional<HostedToolBatchExecution> execution;
    std::exception_ptr exception;
  };
  // Only dispatch is reordered. Results and diagnostics stay in source
  // order, as do the object and depfile lists retained by the caller.
  const auto order = detail::parallel_compile_order(commands);
  std::vector<Slot> results(commands.size());
  std::atomic_size_t next{0};
  std::atomic_bool stop{false};
  const auto run = [&]() noexcept {
    while (!stop.load(std::memory_order_relaxed)) {
      const auto position = next.fetch_add(1, std::memory_order_relaxed);
      if (position >= commands.size())
        break;
      const auto index = order.empty() ? position : order[position];
      auto &slot = results[index];
      try {
        slot.execution = execute_hosted_tool_batch_child(
          toolchain, deadline, compiler, commands[index].arguments, "compilation unit", &stop);
        if (!slot.execution->ok())
          stop.store(true, std::memory_order_relaxed);
      } catch (...) {
        slot.exception = std::current_exception();
        stop.store(true, std::memory_order_relaxed);
      }
    }
  };

  std::vector<std::thread> workers;
  workers.reserve(count - 1);
  std::exception_ptr startup_failure;
  try {
    for (std::size_t i = 1; i < count; ++i)
      workers.emplace_back(run);
    run();
  } catch (...) {
    startup_failure = std::current_exception();
    stop.store(true, std::memory_order_relaxed);
  }
  for (auto &worker : workers)
    worker.join();

  int exit_code = 0;
  const auto report_failure = [&](const std::exception_ptr &exception) {
    exit_code = 125;
    try {
      std::rethrow_exception(exception);
    } catch (const std::exception &ex) {
      diagnostics << "[cmd] compilation worker failed: " << ex.what() << '\n';
    } catch (...) {
      diagnostics << "[cmd] compilation worker failed with an unknown exception\n";
    }
  };
  if (startup_failure)
    report_failure(startup_failure);
  std::size_t succeeded = 0;
  for (const auto &slot : results) {
    if (slot.exception)
      report_failure(slot.exception);
    if (!slot.execution || slot.execution->kind == HostedToolBatchExecutionKind::Cancelled)
      continue;
    if (slot.execution->ok()) {
      ++succeeded;
      continue;
    }
    emit_hosted_tool_batch_execution(diagnostics, *slot.execution);
    if (exit_code == 0 || slot.execution->kind == HostedToolBatchExecutionKind::InfrastructureFailed)
      exit_code = slot.execution->exit_code;
  }
  if (exit_code == 0 && succeeded != commands.size()) {
    diagnostics << "[cmd] compilation stopped without a complete set of objects\n";
    return 125;
  }
  return exit_code;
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
  case HostedToolBatchExecutionKind::Cancelled:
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
