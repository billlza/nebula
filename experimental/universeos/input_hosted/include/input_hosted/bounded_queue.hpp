#pragma once

#include "input_hosted/queue_types.hpp"

#include <array>
#include <cstddef>
#include <cstdint>

namespace nebula::experimental::input_hosted {

namespace detail {
class QueueAuthorityAccess;
}

template <std::size_t Capacity, std::size_t MaxProducers, std::size_t MaxStreams>
class BoundedInputQueue {
  static_assert(Capacity >= 2);
  static_assert(MaxProducers > 0);
  static_assert(MaxStreams > 0);

public:
  // Single-owner contract: all calls for one instance must be serialized by
  // its adapter/event loop. This hot-path model is intentionally not
  // thread-safe; multi-producer adapters serialize through a bounded boundary
  // before calling admit() or drain().
  BoundedInputQueue() noexcept = default;

  [[nodiscard]] QueueAdmission admit(const InputEvent &event,
                                     std::uint64_t acceptance_time_ns) noexcept {
    if (awaiting_discontinuity_) {
      return rejected(QueueError::AwaitingDiscontinuity);
    }
    if (validate_event_shape(event, authority_) != EventShapeError::None ||
        acceptance_time_ns < event.capture_time_ns) {
      return rejected(QueueError::InvalidEvent);
    }

    const ProducerLookup producer = lookup_producer(event.producer);
    if (producer.index == MaxProducers) {
      return rejected(QueueError::ProducerLimit);
    }
    if (!producer.is_new) {
      const ProducerState &state = producers_[producer.index];
      if (event.producer_sequence <= state.last_sequence) {
        return rejected(QueueError::SequenceReplay);
      }
      if (event.capture_time_ns < state.last_capture_time_ns) {
        return rejected(QueueError::CaptureTimeRegression);
      }
    }

    const StreamLookup stream = lookup_stream(event.stream);
    const QueueError lifecycle_error = validate_lifecycle(event, stream);
    if (lifecycle_error != QueueError::None) {
      return rejected(lifecycle_error);
    }

    if (event.kind == EventKind::Touch && event.sample_kind == SampleKind::Actual) {
      discard_predictions(event.stream);
    }

    if (is_coalescible_actual_move(event)) {
      const std::size_t existing = find_coalescible_move(event.stream);
      if (existing != size_) {
        AcceptedEvent &slot = at(existing);
        const std::uint64_t first_capture = slot.first_capture_time_ns;
        const std::uint32_t prior_samples = slot.coalesced_samples;
        slot = make_accepted(event, acceptance_time_ns);
        slot.first_capture_time_ns = first_capture;
        slot.coalesced_samples = prior_samples + 1;
        ++counters_.coalesced;
        commit_producer(event, producer);
        return {QueueAdmissionStatus::Coalesced, QueueError::None, slot.event_id, 0};
      }
    }

    if (size_ == Capacity && event.sample_kind == SampleKind::Predicted) {
      const std::uint64_t event_id = next_event_id_++;
      ++counters_.dropped_predictions;
      commit_producer(event, producer);
      return {QueueAdmissionStatus::PredictionDropped, QueueError::None, event_id, 0};
    }
    if (size_ == Capacity) {
      const std::size_t prediction = find_oldest_prediction();
      if (prediction != size_) {
        erase(prediction);
        ++counters_.dropped_predictions;
      }
    }
    if (size_ == Capacity) {
      const std::size_t cancelled = enter_overflow();
      return {QueueAdmissionStatus::Rejected, QueueError::Overflow, 0, cancelled};
    }

    const AcceptedEvent accepted = make_accepted(event, acceptance_time_ns);
    push(accepted);
    ++counters_.enqueued;
    if (size_ > counters_.high_water) {
      counters_.high_water = size_;
    }
    commit_producer(event, producer);
    commit_lifecycle(event, stream);
    return {QueueAdmissionStatus::Enqueued, QueueError::None, accepted.event_id, 0};
  }

  // Hot-path form: the caller owns and can reuse the bounded result storage.
  // Only the active prefixes identified by count fields are observable.
  void drain_into(QueueDrain<Capacity, MaxStreams> &result) noexcept {
    result.count = 0;
    result.discontinuity = awaiting_discontinuity_;
    result.cancelled_stream_count = pending_cancelled_stream_count_;
    for (std::size_t index = 0; index < pending_cancelled_stream_count_; ++index) {
      result.cancelled_stream_ids[index] = pending_cancelled_stream_ids_[index];
    }
    while (size_ != 0) {
      result.events[result.count++] = at(0);
      pop_front();
    }
    awaiting_discontinuity_ = false;
    for (std::size_t index = 0; index < pending_cancelled_stream_count_; ++index) {
      pending_cancelled_stream_ids_[index] = {};
    }
    pending_cancelled_stream_count_ = 0;
  }

  // Convenience form for control paths and tests. Frame/event-loop code should
  // retain one QueueDrain and call drain_into() to avoid repeated large stack
  // initialization at maximum profiles.
  [[nodiscard]] QueueDrain<Capacity, MaxStreams> drain() noexcept {
    QueueDrain<Capacity, MaxStreams> result{};
    drain_into(result);
    return result;
  }

  [[nodiscard]] const QueueCounters &counters() const noexcept { return counters_; }

  [[nodiscard]] std::size_t size() const noexcept { return size_; }
  [[nodiscard]] bool awaiting_discontinuity() const noexcept { return awaiting_discontinuity_; }

private:
  friend class detail::QueueAuthorityAccess;

  explicit BoundedInputQueue(IngressAuthority authority) noexcept : authority_(authority) {}

  // Non-mutating admission projection for an owner that must enforce a
  // narrower upstream queue bound before committing sequence/rate state.
  [[nodiscard]] std::size_t projected_depth(const InputEvent &event) const noexcept {
    std::size_t remaining = size_;
    if (event.kind == EventKind::Touch && event.sample_kind == SampleKind::Actual) {
      for (std::size_t index = 0; index < size_; ++index) {
        const InputEvent &candidate = at(index).event;
        if (candidate.stream == event.stream && candidate.sample_kind == SampleKind::Predicted) {
          --remaining;
        }
      }
      if (is_coalescible_actual_move(event)) {
        for (std::size_t index = size_; index != 0; --index) {
          const InputEvent &candidate = at(index - 1).event;
          if (candidate.stream == event.stream && candidate.sample_kind == SampleKind::Predicted) {
            continue;
          }
          if (candidate.stream == event.stream && is_coalescible_actual_move(candidate)) {
            return remaining;
          }
          break;
        }
      }
    }
    if (event.sample_kind == SampleKind::Predicted && remaining == Capacity) {
      return remaining;
    }
    if (remaining == Capacity && find_oldest_prediction() != size_) {
      return remaining;
    }
    return remaining + 1;
  }

  // Clears queued and ordering state at an explicit discontinuity boundary.
  // The owning router remains responsible for ordering its corresponding
  // downstream release/cancellation barrier before accepting a new producer.
  [[nodiscard]] std::size_t reset_for_discontinuity() noexcept {
    const std::size_t discarded = size_;
    counters_.discarded_on_discontinuity_reset += discarded;
    producers_ = {};
    streams_ = {};
    head_ = 0;
    size_ = 0;
    awaiting_discontinuity_ = false;
    pending_cancelled_stream_ids_ = {};
    pending_cancelled_stream_count_ = 0;
    return discarded;
  }
  struct ProducerState {
    ProducerId id{};
    std::uint64_t last_sequence{0};
    std::uint64_t last_capture_time_ns{0};
    bool used{false};
  };

  struct StreamState {
    StreamId id{};
    bool active{false};
    bool used{false};
  };

  struct ProducerLookup {
    std::size_t index{MaxProducers};
    bool is_new{false};
  };

  struct StreamLookup {
    std::size_t index{MaxStreams};
    bool is_new{false};
  };

  [[nodiscard]] static QueueAdmission rejected(QueueError error) noexcept {
    return {QueueAdmissionStatus::Rejected, error, 0, 0};
  }

  [[nodiscard]] ProducerLookup lookup_producer(ProducerId id) const noexcept {
    std::size_t free_slot = MaxProducers;
    for (std::size_t index = 0; index < MaxProducers; ++index) {
      if (producers_[index].used && producers_[index].id == id) {
        return {index, false};
      }
      if (!producers_[index].used && free_slot == MaxProducers) {
        free_slot = index;
      }
    }
    return {free_slot, true};
  }

  [[nodiscard]] StreamLookup lookup_stream(StreamId id) const noexcept {
    if (id.value == 0) {
      return {};
    }
    std::size_t free_slot = MaxStreams;
    std::size_t inactive_slot = MaxStreams;
    for (std::size_t index = 0; index < MaxStreams; ++index) {
      if (streams_[index].used && streams_[index].id == id) {
        return {index, false};
      }
      if (!streams_[index].used && free_slot == MaxStreams) {
        free_slot = index;
      } else if (!streams_[index].active && inactive_slot == MaxStreams) {
        inactive_slot = index;
      }
    }
    if (free_slot == MaxStreams) {
      free_slot = inactive_slot;
    }
    return {free_slot, true};
  }

  [[nodiscard]] QueueError validate_lifecycle(const InputEvent &event,
                                              const StreamLookup &stream) const noexcept {
    if (event.lifecycle == Lifecycle::Discrete) {
      return QueueError::None;
    }
    if (stream.index == MaxStreams) {
      return QueueError::StreamLimit;
    }
    const bool active = !stream.is_new && streams_[stream.index].active;
    if (event.lifecycle == Lifecycle::Began) {
      return active ? QueueError::LifecycleViolation : QueueError::None;
    }
    return active ? QueueError::None : QueueError::LifecycleViolation;
  }

  void commit_producer(const InputEvent &event, const ProducerLookup &lookup) noexcept {
    ProducerState &state = producers_[lookup.index];
    state.id = event.producer;
    state.last_sequence = event.producer_sequence;
    if (event.sample_kind != SampleKind::Predicted) {
      state.last_capture_time_ns = event.capture_time_ns;
    }
    state.used = true;
  }

  void commit_lifecycle(const InputEvent &event, const StreamLookup &lookup) noexcept {
    if (event.lifecycle == Lifecycle::Discrete || event.sample_kind == SampleKind::Predicted) {
      return;
    }
    StreamState &state = streams_[lookup.index];
    state.id = event.stream;
    state.used = true;
    state.active = event.lifecycle == Lifecycle::Began || event.lifecycle == Lifecycle::Moved;
  }

  [[nodiscard]] static bool is_coalescible_actual_move(const InputEvent &event) noexcept {
    return event.kind == EventKind::Touch && event.lifecycle == Lifecycle::Moved &&
           event.sample_kind == SampleKind::Actual;
  }

  [[nodiscard]] std::size_t find_coalescible_move(StreamId stream) noexcept {
    if (size_ == 0) {
      return size_;
    }
    const AcceptedEvent &candidate = at(size_ - 1);
    if (candidate.event.stream == stream && is_coalescible_actual_move(candidate.event)) {
      return size_ - 1;
    }
    return size_;
  }

  [[nodiscard]] std::size_t find_oldest_prediction() const noexcept {
    for (std::size_t offset = 0; offset < size_; ++offset) {
      if (at(offset).event.sample_kind == SampleKind::Predicted) {
        return offset;
      }
    }
    return size_;
  }

  void discard_predictions(StreamId stream) noexcept {
    std::size_t write = 0;
    const std::size_t original_size = size_;
    for (std::size_t read = 0; read < original_size; ++read) {
      const AcceptedEvent candidate = at(read);
      if (candidate.event.stream == stream &&
          candidate.event.sample_kind == SampleKind::Predicted) {
        ++counters_.dropped_predictions;
      } else {
        if (write != read) {
          at(write) = candidate;
        }
        ++write;
      }
    }
    size_ = write;
  }

  [[nodiscard]] AcceptedEvent make_accepted(const InputEvent &event,
                                            std::uint64_t acceptance_time_ns) noexcept {
    return {event, next_event_id_++, acceptance_time_ns, event.capture_time_ns, 0};
  }

  [[nodiscard]] AcceptedEvent &at(std::size_t logical_index) noexcept {
    return storage_[(head_ + logical_index) % Capacity];
  }

  [[nodiscard]] const AcceptedEvent &at(std::size_t logical_index) const noexcept {
    return storage_[(head_ + logical_index) % Capacity];
  }

  void push(const AcceptedEvent &event) noexcept {
    at(size_) = event;
    ++size_;
  }

  void pop_front() noexcept {
    head_ = (head_ + 1) % Capacity;
    --size_;
  }

  void erase(std::size_t logical_index) noexcept {
    for (std::size_t index = logical_index; index + 1 < size_; ++index) {
      at(index) = at(index + 1);
    }
    --size_;
  }

  [[nodiscard]] std::size_t enter_overflow() noexcept {
    std::size_t cancelled = 0;
    for (StreamState &state : streams_) {
      if (state.used && state.active) {
        pending_cancelled_stream_ids_[cancelled] = state.id;
        state.active = false;
        ++cancelled;
      }
    }
    ++counters_.overflows;
    counters_.dropped_on_overflow += size_;
    head_ = 0;
    size_ = 0;
    awaiting_discontinuity_ = true;
    pending_cancelled_stream_count_ = cancelled;
    return cancelled;
  }

  std::array<AcceptedEvent, Capacity> storage_{};
  std::array<ProducerState, MaxProducers> producers_{};
  std::array<StreamState, MaxStreams> streams_{};
  std::size_t head_{0};
  std::size_t size_{0};
  std::uint64_t next_event_id_{1};
  QueueCounters counters_{};
  IngressAuthority authority_{IngressAuthority::PlatformIngress};
  bool awaiting_discontinuity_{false};
  std::array<StreamId, MaxStreams> pending_cancelled_stream_ids_{};
  std::size_t pending_cancelled_stream_count_{0};
};

} // namespace nebula::experimental::input_hosted
