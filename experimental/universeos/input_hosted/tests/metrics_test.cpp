#include "input_hosted/metrics.hpp"
#include "test_support.hpp"

#include <cstdint>

namespace uos = nebula::experimental::input_hosted;

namespace {

uos::TraceError complete_trace(uos::InputMetrics &metrics, std::uint64_t id, std::uint64_t capture,
                               std::uint64_t latency) {
  if (metrics.begin({id}, capture) != uos::TraceError::None ||
      metrics.mark({id}, uos::TraceStage::Ingress, capture + 1) != uos::TraceError::None ||
      metrics.mark({id}, uos::TraceStage::Routed, capture + 2) != uos::TraceError::None ||
      metrics.mark({id}, uos::TraceStage::Committed, capture + 3) != uos::TraceError::None ||
      metrics.mark({id}, uos::TraceStage::Submitted, capture + 4) != uos::TraceError::None) {
    return uos::TraceError::StageOrder;
  }
  return metrics.mark({id}, uos::TraceStage::Presented, capture + latency);
}

void test_trace_errors_and_capacity(uos::test::Context &context) {
  uos::InputMetrics metrics;
  UOS_CHECK(context, metrics.begin({}, 1) == uos::TraceError::MissingIdentity);
  UOS_CHECK(context, metrics.begin({1}, 100) == uos::TraceError::None);
  UOS_CHECK(context, metrics.begin({1}, 100) == uos::TraceError::DuplicateTrace);
  UOS_CHECK(context,
            metrics.mark({2}, uos::TraceStage::Ingress, 101) == uos::TraceError::UnknownTrace);
  UOS_CHECK(context,
            metrics.mark({1}, uos::TraceStage::Routed, 101) == uos::TraceError::StageOrder);
  UOS_CHECK(context, metrics.mark({1}, static_cast<uos::TraceStage>(255), 101) ==
                       uos::TraceError::InvalidStage);
  UOS_CHECK(context, metrics.mark({1}, uos::TraceStage::Ingress, 99) ==
                       uos::TraceError::TimestampRegression);
  UOS_CHECK(context, metrics.cancel({1}) == uos::TraceError::None);
  UOS_CHECK(context, metrics.cancel({1}) == uos::TraceError::UnknownTrace);

  for (std::size_t index = 0; index < uos::kTraceCapacity; ++index) {
    UOS_CHECK(context, metrics.begin({index + 10}, 100) == uos::TraceError::None);
  }
  UOS_CHECK(context, metrics.begin({1'000}, 100) == uos::TraceError::TraceCapacity);
  UOS_CHECK(context, metrics.report().trace_high_water == uos::kTraceCapacity);
}

void test_percentiles_histogram_and_queue_metrics(uos::test::Context &context) {
  uos::InputMetrics metrics;
  for (std::uint64_t index = 1; index <= 100; ++index) {
    UOS_CHECK(context,
              complete_trace(metrics, index, 1'000, index * 1'000'000) == uos::TraceError::None);
  }
  const uos::QueueCounters queue{10, 7, 3, 2, 5, 0, 9};
  metrics.set_queue_counters(queue);
  const auto report = metrics.report();
  UOS_CHECK(context, report.has_latency);
  UOS_CHECK(context, report.latency_samples == 100);
  UOS_CHECK(context, report.p50_ns == 50'000'000);
  UOS_CHECK(context, report.p95_ns == 95'000'000);
  UOS_CHECK(context, report.p99_ns == 99'000'000);
  UOS_CHECK(context, report.max_ns == 100'000'000);
  UOS_CHECK(context, report.hosted_hitch_count == 84);
  UOS_CHECK(context, report.queue_high_water == 9);
  UOS_CHECK(context, report.coalesced_count == 7);
  UOS_CHECK(context, report.dropped_predictions == 3);
  UOS_CHECK(context, report.dropped_on_overflow == 5);
  UOS_CHECK(context, report.overflow_count == 2);
  std::uint64_t histogram_total = 0;
  for (const std::uint64_t bucket : report.histogram) {
    histogram_total += bucket;
  }
  UOS_CHECK(context, histogram_total == 100);
}

void test_latency_sample_capacity_is_explicit(uos::test::Context &context) {
  uos::InputMetrics metrics;
  for (std::size_t index = 0; index < uos::kLatencySampleCapacity; ++index) {
    UOS_CHECK(context, complete_trace(metrics, index + 1, 100, 10) == uos::TraceError::None);
  }
  UOS_CHECK(context, complete_trace(metrics, 10'000, 100, 10) == uos::TraceError::SampleCapacity);
  const auto report = metrics.report();
  UOS_CHECK(context, report.latency_samples == uos::kLatencySampleCapacity);
  UOS_CHECK(context, report.metric_capacity_drops == 1);
  UOS_CHECK(context, metrics.active_traces() == 0);
}

} // namespace

int main() {
  uos::test::Context context;
  test_trace_errors_and_capacity(context);
  test_percentiles_histogram_and_queue_metrics(context);
  test_latency_sample_capacity_is_explicit(context);
  return context.result();
}
