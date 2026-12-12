#pragma once

#include "input_hosted/queue_types.hpp"

#include <array>
#include <cstddef>
#include <cstdint>

namespace nebula::experimental::input_hosted {

enum class TraceStage : std::uint8_t {
  Ingress = 1,
  Routed = 2,
  Committed = 3,
  Submitted = 4,
  Presented = 5,
};

enum class TraceError : std::uint8_t {
  None,
  MissingIdentity,
  DuplicateTrace,
  TraceCapacity,
  UnknownTrace,
  InvalidStage,
  StageOrder,
  TimestampRegression,
  SampleCapacity,
};

inline constexpr std::size_t kTraceCapacity = 64;
inline constexpr std::size_t kLatencySampleCapacity = 256;
inline constexpr std::size_t kHistogramBucketCount = 12;
inline constexpr std::uint64_t kHostedHitchThresholdNs = 16'666'667ULL;

struct MetricsReport {
  bool has_latency{false};
  std::uint64_t p50_ns{0};
  std::uint64_t p95_ns{0};
  std::uint64_t p99_ns{0};
  std::uint64_t max_ns{0};
  std::size_t latency_samples{0};
  std::array<std::uint64_t, kHistogramBucketCount> histogram{};
  std::size_t trace_high_water{0};
  std::size_t queue_high_water{0};
  std::uint64_t coalesced_count{0};
  std::uint64_t dropped_predictions{0};
  std::uint64_t dropped_on_overflow{0};
  std::uint64_t overflow_count{0};
  std::uint64_t hosted_hitch_count{0};
  std::uint64_t metric_capacity_drops{0};
};

class InputMetrics {
public:
  // Single-owner mutable aggregation. Producers hand off ordered observations
  // at an adapter boundary; concurrent calls to this object are unsupported.
  [[nodiscard]] TraceError begin(TraceId trace, std::uint64_t capture_time_ns) noexcept;
  [[nodiscard]] TraceError mark(TraceId trace, TraceStage stage, std::uint64_t time_ns) noexcept;
  [[nodiscard]] TraceError cancel(TraceId trace) noexcept;
  void set_queue_counters(const QueueCounters &counters) noexcept { queue_counters_ = counters; }

  [[nodiscard]] MetricsReport report() const noexcept;
  [[nodiscard]] std::size_t active_traces() const noexcept;

private:
  struct TraceSlot {
    TraceId id{};
    std::array<std::uint64_t, 6> times{};
    std::uint8_t next_stage{1};
    bool used{false};
  };

  [[nodiscard]] std::size_t find_trace(TraceId trace) const noexcept;
  [[nodiscard]] std::size_t find_free_trace() const noexcept;
  void record_latency(std::uint64_t latency_ns) noexcept;

  std::array<TraceSlot, kTraceCapacity> traces_{};
  std::array<std::uint64_t, kLatencySampleCapacity> latency_samples_{};
  std::array<std::uint64_t, kHistogramBucketCount> histogram_{};
  std::size_t latency_sample_count_{0};
  std::size_t trace_high_water_{0};
  std::uint64_t hitch_count_{0};
  std::uint64_t metric_capacity_drops_{0};
  QueueCounters queue_counters_{};
};

} // namespace nebula::experimental::input_hosted
