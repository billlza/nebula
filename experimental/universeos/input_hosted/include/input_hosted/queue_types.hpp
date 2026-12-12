#pragma once

#include "input_hosted/core_event.hpp"

#include <array>
#include <cstddef>
#include <cstdint>

namespace nebula::experimental::input_hosted {

enum class QueueError : std::uint8_t {
  None,
  InvalidEvent,
  SequenceReplay,
  CaptureTimeRegression,
  ProducerLimit,
  StreamLimit,
  LifecycleViolation,
  Overflow,
  AwaitingDiscontinuity,
};

enum class QueueAdmissionStatus : std::uint8_t {
  Enqueued,
  Coalesced,
  PredictionDropped,
  Rejected,
};

struct QueueAdmission {
  QueueAdmissionStatus status{QueueAdmissionStatus::Rejected};
  QueueError error{QueueError::None};
  std::uint64_t event_id{0};
  std::size_t cancelled_streams{0};
};

struct QueueCounters {
  std::uint64_t enqueued{0};
  std::uint64_t coalesced{0};
  std::uint64_t dropped_predictions{0};
  std::uint64_t overflows{0};
  std::uint64_t dropped_on_overflow{0};
  std::uint64_t discarded_on_discontinuity_reset{0};
  std::size_t high_water{0};
};

struct AcceptedEvent {
  InputEvent event{};
  std::uint64_t event_id{0};
  std::uint64_t acceptance_time_ns{0};
  std::uint64_t first_capture_time_ns{0};
  std::uint32_t coalesced_samples{0};
};

template <std::size_t Capacity, std::size_t MaxCancelledStreams> struct QueueDrain {
  std::array<AcceptedEvent, Capacity> events{};
  std::array<StreamId, MaxCancelledStreams> cancelled_stream_ids{};
  std::size_t count{0};
  bool discontinuity{false};
  std::size_t cancelled_stream_count{0};
};

} // namespace nebula::experimental::input_hosted
