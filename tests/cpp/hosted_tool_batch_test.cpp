#include "cli/hosted_tool_batch.hpp"

#include <iostream>
#include <sstream>
#include <string_view>
#include <vector>

namespace {

void expect(bool condition, std::string_view message, int &failures) {
  if (condition)
    return;
  std::cerr << "hosted_tool_batch_test: " << message << '\n';
  ++failures;
}

} // namespace

int main() {
  int failures = 0;
  using nebula::cli::detail::hosted_compile_jobs;
  expect(hosted_compile_jobs(nullptr, 0) == 1, "unknown hardware uses one worker", failures);
  expect(hosted_compile_jobs(nullptr, 3) == 3, "respect small hosts", failures);
  expect(hosted_compile_jobs(nullptr, 128) == 4, "limit automatic concurrency", failures);
  expect(hosted_compile_jobs("1", 16) == 1, "explicit serial compilation", failures);
  expect(hosted_compile_jobs("8", 16) == 8, "maximum requested concurrency", failures);
  for (const char *bad : {"", "0", "-1", "9", "2x", " 2", "999999999999999999"}) {
    expect(!hosted_compile_jobs(bad, 2), "invalid job limit was accepted", failures);
  }
  using enum NativeSourceLanguage;
  using nebula::cli::HostedCompileCommand;
  using nebula::cli::detail::parallel_compile_order;
  const std::vector<HostedCompileCommand> ordered{{Cxx, {}}, {Cxx, {}}, {C, {}}, {Asm, {}}};
  expect(parallel_compile_order({}).empty() && parallel_compile_order(ordered).empty(),
         "an already grouped batch must keep its original indices", failures);
  const std::vector<HostedCompileCommand> mixed{
    {Cxx, {}}, {C, {}}, {Asm, {}}, {Cxx, {}}, {C, {}}, {Cxx, {}}};
  expect(parallel_compile_order(mixed) == std::vector<std::size_t>{0, 3, 5, 1, 2, 4},
         "C++ work must start early without changing relative order in either group", failures);

  const auto full_budget =
    nebula::cli::detail::remaining_hosted_tool_batch_timeout(300'000U, 0U);
  expect(full_budget == 300'000U, "fresh batch retains its complete budget", failures);
  const auto final_millisecond =
    nebula::cli::detail::remaining_hosted_tool_batch_timeout(300'000U, 299'999U);
  expect(final_millisecond == 1U, "batch exposes only its remaining budget", failures);
  expect(!nebula::cli::detail::remaining_hosted_tool_batch_timeout(300'000U, 300'000U)
            .has_value(),
         "batch expires at its exact deadline", failures);
  expect(!nebula::cli::detail::remaining_hosted_tool_batch_timeout(300'000U, 900'000U)
            .has_value(),
         "elapsed time cannot revive an expired batch", failures);
  expect(!nebula::cli::detail::remaining_hosted_tool_batch_timeout(0U, 0U).has_value(),
         "zero is not an unbounded batch budget", failures);

  const auto child_selected_124 = nebula::cli::detail::classify_hosted_tool_batch_execution(
    124, false, {}, "dependency scan", 300'000U);
  expect(child_selected_124.kind == nebula::cli::HostedToolBatchExecutionKind::ChildFailed &&
           child_selected_124.detail.find("child selected exit status 124") != std::string::npos,
         "child-selected 124 remains distinct from a timeout", failures);
  const auto confirmed_timeout = nebula::cli::detail::classify_hosted_tool_batch_execution(
    124, true, {}, "dependency scan", 300'000U);
  expect(confirmed_timeout.kind == nebula::cli::HostedToolBatchExecutionKind::TimedOut &&
           confirmed_timeout.detail.find("timed out") != std::string::npos,
         "confirmed timeout has an explicit diagnostic", failures);
  const auto uncertain_timeout = nebula::cli::detail::classify_hosted_tool_batch_execution(
    125, true, "containment cleanup was not confirmed", "dependency scan", 300'000U);
  expect(uncertain_timeout.kind ==
           nebula::cli::HostedToolBatchExecutionKind::InfrastructureFailed &&
           uncertain_timeout.detail == "containment cleanup was not confirmed",
         "unconfirmed timeout cleanup remains an infrastructure failure", failures);

  const auto success = nebula::cli::detail::classify_hosted_tool_batch_completion(0, true, {});
  expect(success.exit_code == 0 && success.toolchain_unchanged &&
           !success.operation_budget_exhausted && success.toolchain_detail.empty(),
         "stable successful batch", failures);

  const auto child_failure =
    nebula::cli::detail::classify_hosted_tool_batch_completion(17, true, {});
  expect(child_failure.exit_code == 17 && child_failure.toolchain_unchanged,
         "stable child failure preserves its status", failures);

  const auto timeout = nebula::cli::detail::classify_hosted_tool_batch_completion(124, true, {});
  expect(timeout.exit_code == 124 && timeout.toolchain_unchanged,
         "stable timeout preserves its status", failures);

  const auto drift =
    nebula::cli::detail::classify_hosted_tool_batch_completion(17, false, "compiler changed");
  expect(drift.exit_code == 125 && !drift.toolchain_unchanged &&
           drift.toolchain_detail == "compiler changed",
         "toolchain drift overrides a child failure", failures);
  expect(nebula::cli::describe_hosted_tool_batch_drift(drift, "compilation", "child exit 17") ==
           "hosted toolchain changed during compilation: compiler changed; compilation also "
           "failed: child exit 17",
         "toolchain drift remains the primary diagnostic", failures);
  std::ostringstream emitted;
  nebula::cli::emit_hosted_tool_batch_drift(emitted, drift);
  expect(emitted.str().find("compiler changed") != std::string::npos,
         "toolchain drift is observable", failures);

  const auto missing_detail =
    nebula::cli::detail::classify_hosted_tool_batch_completion(0, false, {});
  expect(missing_detail.exit_code == 125 && !missing_detail.toolchain_detail.empty(),
         "toolchain drift cannot lose its diagnostic", failures);
  return failures == 0 ? 0 : 1;
}
