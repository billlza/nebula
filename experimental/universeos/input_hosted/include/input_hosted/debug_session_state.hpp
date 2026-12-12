#pragma once

#include "input_hosted/debug_policy.hpp"

#include <array>
#include <cstddef>
#include <cstdint>

namespace nebula::experimental::input_hosted {

inline constexpr std::size_t kMaxDebugActiveCompositions = 16;

struct DebugPressedKey {
  std::uint32_t usage{0};
  std::uint8_t modifiers{0};
};

template <std::size_t MaxStreams> struct DebugSessionReset {
  std::uint64_t session_id{0};
  ProducerId producer{};
  DeviceId device{};
  SurfaceId surface{};
  std::uint64_t user_generation{0};
  std::uint64_t surface_generation{0};
  DebugRevocationReason reason{DebugRevocationReason::None};
  // Only prefixes selected by the count fields are observable. Reused output
  // storage may retain unspecified values beyond those prefixes.
  std::array<DebugPressedKey, kMaxDebugActiveKeys> pressed_keys{};
  std::array<std::uint64_t, kMaxDebugActiveCompositions> composition_ids{};
  std::array<StreamId, MaxStreams> active_streams{};
  std::size_t pressed_key_count{0};
  std::size_t composition_count{0};
  std::size_t active_stream_count{0};
  std::size_t discarded_queued_events{0};

  [[nodiscard]] bool required() const noexcept { return reason != DebugRevocationReason::None; }
};

namespace detail {

template <typename Value, std::size_t Size>
void clear_active_prefix(std::array<Value, Size> &values, std::size_t count) noexcept {
  const std::size_t bounded_count = count < Size ? count : Size;
  for (std::size_t index = 0; index < bounded_count; ++index) {
    values[index] = {};
  }
}

template <std::size_t MaxStreams>
void clear_reused_reset(DebugSessionReset<MaxStreams> &reset) noexcept {
  clear_active_prefix(reset.pressed_keys, reset.pressed_key_count);
  clear_active_prefix(reset.composition_ids, reset.composition_count);
  clear_active_prefix(reset.active_streams, reset.active_stream_count);
  reset.session_id = 0;
  reset.producer = {};
  reset.device = {};
  reset.surface = {};
  reset.user_generation = 0;
  reset.surface_generation = 0;
  reset.reason = DebugRevocationReason::None;
  reset.pressed_key_count = 0;
  reset.composition_count = 0;
  reset.active_stream_count = 0;
  reset.discarded_queued_events = 0;
}

template <std::size_t MaxStreams> class DebugActiveState {
  static_assert(MaxStreams > 0);

  template <std::size_t Capacity, std::size_t MaxProducers, std::size_t IngressMaxStreams>
  friend class ::nebula::experimental::input_hosted::DebugInputIngress;

private:
  DebugActiveState() = default;

  [[nodiscard]] DebugPolicyError validate(const InputEvent &event) const noexcept {
    if (event.kind == EventKind::Key) {
      const auto *key = std::get_if<KeyPayload>(&event.payload);
      if (key == nullptr || (key->transition == CoreKeyTransition::Up && key->repeat)) {
        return DebugPolicyError::InvalidEvent;
      }
      const std::size_t index = find_key(key->usage);
      if (key->transition == CoreKeyTransition::Down) {
        if (key->repeat) {
          return index == pressed_key_count_ ? DebugPolicyError::InvalidEvent
                                             : DebugPolicyError::None;
        }
        if (index != pressed_key_count_) {
          return DebugPolicyError::InvalidEvent;
        }
        return pressed_key_count_ == pressed_keys_.size() ? DebugPolicyError::ActiveStateLimit
                                                          : DebugPolicyError::None;
      }
      return index == pressed_key_count_ ? DebugPolicyError::InvalidEvent : DebugPolicyError::None;
    }
    if (event.kind == EventKind::Text) {
      const auto *text = std::get_if<TextPayload>(&event.payload);
      if (text == nullptr) {
        return DebugPolicyError::InvalidEvent;
      }
      if (text->kind == CoreTextKind::Committed) {
        return DebugPolicyError::None;
      }
      const std::size_t index = find_composition(text->composition_id);
      if (text->kind == CoreTextKind::CompositionBegan) {
        if (index != composition_count_) {
          return DebugPolicyError::InvalidEvent;
        }
        return composition_count_ == composition_ids_.size() ? DebugPolicyError::ActiveStateLimit
                                                             : DebugPolicyError::None;
      }
      return index == composition_count_ ? DebugPolicyError::InvalidEvent : DebugPolicyError::None;
    }
    if (event.kind == EventKind::Touch) {
      const std::size_t index = find_stream(event.stream);
      if (event.lifecycle == Lifecycle::Began) {
        if (index != active_stream_count_) {
          return DebugPolicyError::InvalidEvent;
        }
        return active_stream_count_ == active_streams_.size() ? DebugPolicyError::ActiveStateLimit
                                                              : DebugPolicyError::None;
      }
      return index == active_stream_count_ ? DebugPolicyError::InvalidEvent
                                           : DebugPolicyError::None;
    }
    return DebugPolicyError::None;
  }

  void commit(const InputEvent &event) noexcept {
    if (event.kind == EventKind::Key) {
      const auto &key = std::get<KeyPayload>(event.payload);
      if (key.transition == CoreKeyTransition::Down && !key.repeat) {
        pressed_keys_[pressed_key_count_++] = {key.usage, key.modifiers};
      } else if (key.transition == CoreKeyTransition::Up) {
        erase(pressed_keys_, pressed_key_count_, find_key(key.usage));
      }
      return;
    }
    if (event.kind == EventKind::Text) {
      const auto &text = std::get<TextPayload>(event.payload);
      if (text.kind == CoreTextKind::CompositionBegan) {
        composition_ids_[composition_count_++] = text.composition_id;
      } else if (text.kind == CoreTextKind::CompositionCommitted ||
                 text.kind == CoreTextKind::CompositionCancelled) {
        erase(composition_ids_, composition_count_, find_composition(text.composition_id));
      }
      return;
    }
    if (event.kind != EventKind::Touch || event.sample_kind == SampleKind::Predicted ||
        event.sample_kind == SampleKind::CoalescedActual) {
      return;
    }
    if (event.lifecycle == Lifecycle::Began) {
      active_streams_[active_stream_count_++] = event.stream;
    } else if (event.lifecycle == Lifecycle::Ended || event.lifecycle == Lifecycle::Cancelled) {
      erase(active_streams_, active_stream_count_, find_stream(event.stream));
    }
  }

  void take_reset_into(const DebugSessionConfig &config, DebugRevocationReason reason,
                       std::size_t discarded_queued_events,
                       DebugSessionReset<MaxStreams> &reset) noexcept {
    clear_reused_reset(reset);
    reset.session_id = config.session_id;
    reset.producer = config.injected_producer;
    reset.device = config.bound_device;
    reset.surface = config.allowed_surface;
    reset.user_generation = config.user_generation;
    reset.surface_generation = config.surface_generation;
    reset.reason = reason;
    reset.pressed_key_count = pressed_key_count_;
    reset.composition_count = composition_count_;
    reset.active_stream_count = active_stream_count_;
    reset.discarded_queued_events = discarded_queued_events;
    for (std::size_t index = 0; index < pressed_key_count_; ++index) {
      reset.pressed_keys[index] = pressed_keys_[index];
    }
    for (std::size_t index = 0; index < composition_count_; ++index) {
      reset.composition_ids[index] = composition_ids_[index];
    }
    for (std::size_t index = 0; index < active_stream_count_; ++index) {
      reset.active_streams[index] = active_streams_[index];
    }
    clear();
  }

  void clear() noexcept {
    clear_active_prefix(pressed_keys_, pressed_key_count_);
    clear_active_prefix(composition_ids_, composition_count_);
    clear_active_prefix(active_streams_, active_stream_count_);
    pressed_key_count_ = 0;
    composition_count_ = 0;
    active_stream_count_ = 0;
  }

private:
  [[nodiscard]] std::size_t find_key(std::uint32_t usage) const noexcept {
    for (std::size_t index = 0; index < pressed_key_count_; ++index) {
      if (pressed_keys_[index].usage == usage) {
        return index;
      }
    }
    return pressed_key_count_;
  }

  [[nodiscard]] std::size_t find_composition(std::uint64_t composition_id) const noexcept {
    for (std::size_t index = 0; index < composition_count_; ++index) {
      if (composition_ids_[index] == composition_id) {
        return index;
      }
    }
    return composition_count_;
  }

  [[nodiscard]] std::size_t find_stream(StreamId stream) const noexcept {
    for (std::size_t index = 0; index < active_stream_count_; ++index) {
      if (active_streams_[index] == stream) {
        return index;
      }
    }
    return active_stream_count_;
  }

  template <typename Value, std::size_t Size>
  static void erase(std::array<Value, Size> &values, std::size_t &count,
                    std::size_t index) noexcept {
    for (std::size_t next = index + 1; next < count; ++next) {
      values[next - 1] = values[next];
    }
    --count;
    values[count] = {};
  }

  std::array<DebugPressedKey, kMaxDebugActiveKeys> pressed_keys_{};
  std::array<std::uint64_t, kMaxDebugActiveCompositions> composition_ids_{};
  std::array<StreamId, MaxStreams> active_streams_{};
  std::size_t pressed_key_count_{0};
  std::size_t composition_count_{0};
  std::size_t active_stream_count_{0};
};

} // namespace detail
} // namespace nebula::experimental::input_hosted
