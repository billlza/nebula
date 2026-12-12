#include "input_hosted/metrics.hpp"

#include <algorithm>

namespace nebula::experimental::input_hosted {
namespace {

constexpr std::array<std::uint64_t, kHistogramBucketCount - 1> kBucketUpperBoundsNs{
  250'000,    500'000,    1'000'000,  2'000'000,  4'000'000,  8'000'000,
  12'000'000, 16'666'667, 25'000'000, 50'000'000, 100'000'000};

[[nodiscard]] bool valid_stage(TraceStage stage) noexcept {
  switch (stage) {
  case TraceStage::Ingress:
  case TraceStage::Routed:
  case TraceStage::Committed:
  case TraceStage::Submitted:
  case TraceStage::Presented:
    return true;
  }
  return false;
}

[[nodiscard]] std::uint64_t
percentile(const std::array<std::uint64_t, kLatencySampleCapacity> &sorted, std::size_t count,
           std::size_t numerator) noexcept {
  const std::size_t rank = (count * numerator + 99) / 100;
  return sorted[rank == 0 ? 0 : rank - 1];
}

} // namespace

TraceError InputMetrics::begin(TraceId trace, std::uint64_t capture_time_ns) noexcept {
  if (trace.value == 0 || capture_time_ns == 0) {
    return TraceError::MissingIdentity;
  }
  if (find_trace(trace) != traces_.size()) {
    return TraceError::DuplicateTrace;
  }
  const std::size_t slot = find_free_trace();
  if (slot == traces_.size()) {
    return TraceError::TraceCapacity;
  }
  traces_[slot] = {};
  traces_[slot].id = trace;
  traces_[slot].times[0] = capture_time_ns;
  traces_[slot].next_stage = 1;
  traces_[slot].used = true;
  const std::size_t active = active_traces();
  if (active > trace_high_water_) {
    trace_high_water_ = active;
  }
  return TraceError::None;
}

TraceError InputMetrics::mark(TraceId trace, TraceStage stage, std::uint64_t time_ns) noexcept {
  if (!valid_stage(stage)) {
    return TraceError::InvalidStage;
  }
  const std::size_t slot = find_trace(trace);
  if (slot == traces_.size()) {
    return TraceError::UnknownTrace;
  }
  TraceSlot &record = traces_[slot];
  const auto stage_index = static_cast<std::uint8_t>(stage);
  if (stage_index != record.next_stage) {
    return TraceError::StageOrder;
  }
  if (time_ns < record.times[stage_index - 1]) {
    return TraceError::TimestampRegression;
  }
  record.times[stage_index] = time_ns;
  ++record.next_stage;
  if (stage != TraceStage::Presented) {
    return TraceError::None;
  }
  if (latency_sample_count_ == latency_samples_.size()) {
    ++metric_capacity_drops_;
    record = {};
    return TraceError::SampleCapacity;
  }
  record_latency(time_ns - record.times[0]);
  record = {};
  return TraceError::None;
}

TraceError InputMetrics::cancel(TraceId trace) noexcept {
  const std::size_t slot = find_trace(trace);
  if (slot == traces_.size()) {
    return TraceError::UnknownTrace;
  }
  traces_[slot] = {};
  return TraceError::None;
}

MetricsReport InputMetrics::report() const noexcept {
  MetricsReport result{};
  result.latency_samples = latency_sample_count_;
  result.histogram = histogram_;
  result.trace_high_water = trace_high_water_;
  result.queue_high_water = queue_counters_.high_water;
  result.coalesced_count = queue_counters_.coalesced;
  result.dropped_predictions = queue_counters_.dropped_predictions;
  result.dropped_on_overflow = queue_counters_.dropped_on_overflow;
  result.overflow_count = queue_counters_.overflows;
  result.hosted_hitch_count = hitch_count_;
  result.metric_capacity_drops = metric_capacity_drops_;
  if (latency_sample_count_ == 0) {
    return result;
  }
  auto sorted = latency_samples_;
  std::sort(sorted.begin(), sorted.begin() + latency_sample_count_);
  result.has_latency = true;
  result.p50_ns = percentile(sorted, latency_sample_count_, 50);
  result.p95_ns = percentile(sorted, latency_sample_count_, 95);
  result.p99_ns = percentile(sorted, latency_sample_count_, 99);
  result.max_ns = sorted[latency_sample_count_ - 1];
  return result;
}

std::size_t InputMetrics::active_traces() const noexcept {
  std::size_t count = 0;
  for (const TraceSlot &slot : traces_) {
    count += slot.used ? 1 : 0;
  }
  return count;
}

std::size_t InputMetrics::find_trace(TraceId trace) const noexcept {
  for (std::size_t index = 0; index < traces_.size(); ++index) {
    if (traces_[index].used && traces_[index].id == trace) {
      return index;
    }
  }
  return traces_.size();
}

std::size_t InputMetrics::find_free_trace() const noexcept {
  for (std::size_t index = 0; index < traces_.size(); ++index) {
    if (!traces_[index].used) {
      return index;
    }
  }
  return traces_.size();
}

void InputMetrics::record_latency(std::uint64_t latency_ns) noexcept {
  latency_samples_[latency_sample_count_++] = latency_ns;
  std::size_t bucket = 0;
  while (bucket < kBucketUpperBoundsNs.size() && latency_ns > kBucketUpperBoundsNs[bucket]) {
    ++bucket;
  }
  ++histogram_[bucket];
  if (latency_ns > kHostedHitchThresholdNs) {
    ++hitch_count_;
  }
}

} // namespace nebula::experimental::input_hosted
