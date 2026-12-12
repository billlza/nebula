#pragma once

#include "input_hosted/utf8.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <variant>

namespace nebula::experimental::input_hosted {

inline constexpr std::uint16_t kInputEventSchemaVersion = 1;

struct ProducerId {
  std::uint64_t value{0};
  friend constexpr bool operator==(ProducerId, ProducerId) = default;
};

struct DeviceId {
  std::uint64_t value{0};
  friend constexpr bool operator==(DeviceId, DeviceId) = default;
};

struct SurfaceId {
  std::uint64_t value{0};
  friend constexpr bool operator==(SurfaceId, SurfaceId) = default;
};

struct StreamId {
  std::uint64_t value{0};
  friend constexpr bool operator==(StreamId, StreamId) = default;
};

struct TraceId {
  std::uint64_t value{0};
  friend constexpr bool operator==(TraceId, TraceId) = default;
};

enum class InputSource : std::uint8_t {
  Physical,
  PlatformSynthetic,
  SyntheticDebug,
};

enum class IngressAuthority : std::uint8_t {
  PlatformIngress,
  DebugInjection,
};

enum class Lifecycle : std::uint8_t {
  Discrete,
  Began,
  Moved,
  Ended,
  Cancelled,
};

enum class SampleKind : std::uint8_t {
  Actual,
  CoalescedActual,
  Predicted,
};

enum class EventKind : std::uint8_t {
  Key,
  Text,
  Touch,
  Command,
  Focus,
};

enum class CoreKeyTransition : std::uint8_t {
  Down,
  Up,
};

struct KeyPayload {
  std::uint32_t usage{0};
  std::uint8_t modifiers{0};
  CoreKeyTransition transition{CoreKeyTransition::Down};
  bool repeat{false};
};

inline constexpr std::size_t kCoreTextCapacity = 96;

enum class CoreTextKind : std::uint8_t {
  Committed,
  CompositionBegan,
  CompositionUpdated,
  CompositionCommitted,
  CompositionCancelled,
};

struct TextPayload {
  std::array<char, kCoreTextCapacity> bytes{};
  std::size_t size{0};
  std::uint64_t composition_id{0};
  CoreTextKind kind{CoreTextKind::Committed};
};

struct TouchPayload {
  std::int32_t x_subpixels{0};
  std::int32_t y_subpixels{0};
  std::uint16_t pressure_milli{0};
};

struct CommandPayload {
  std::uint32_t command{0};
};

struct FocusPayload {
  std::uint64_t previous_responder{0};
  std::uint64_t next_responder{0};
};

using EventPayload =
  std::variant<KeyPayload, TextPayload, TouchPayload, CommandPayload, FocusPayload>;

struct InputEvent {
  std::uint16_t schema_version{kInputEventSchemaVersion};
  ProducerId producer{};
  std::uint64_t producer_sequence{0};
  DeviceId device{};
  SurfaceId surface{};
  StreamId stream{};
  TraceId trace{};
  std::uint64_t capture_time_ns{0};
  InputSource source{InputSource::Physical};
  EventKind kind{EventKind::Key};
  Lifecycle lifecycle{Lifecycle::Discrete};
  SampleKind sample_kind{SampleKind::Actual};
  EventPayload payload{KeyPayload{}};
};

enum class EventShapeError : std::uint8_t {
  None,
  UnsupportedSchema,
  MissingIdentity,
  InvalidStream,
  InvalidSampleKind,
  InvalidEnum,
  UnauthorizedSource,
  PayloadKindMismatch,
  InvalidPayload,
};

[[nodiscard]] constexpr bool valid_source(InputSource source) noexcept {
  switch (source) {
  case InputSource::Physical:
  case InputSource::PlatformSynthetic:
  case InputSource::SyntheticDebug:
    return true;
  }
  return false;
}

[[nodiscard]] constexpr bool valid_lifecycle(Lifecycle lifecycle) noexcept {
  switch (lifecycle) {
  case Lifecycle::Discrete:
  case Lifecycle::Began:
  case Lifecycle::Moved:
  case Lifecycle::Ended:
  case Lifecycle::Cancelled:
    return true;
  }
  return false;
}

[[nodiscard]] constexpr bool valid_sample_kind(SampleKind kind) noexcept {
  switch (kind) {
  case SampleKind::Actual:
  case SampleKind::CoalescedActual:
  case SampleKind::Predicted:
    return true;
  }
  return false;
}

[[nodiscard]] constexpr bool valid_text_kind(CoreTextKind kind) noexcept {
  switch (kind) {
  case CoreTextKind::Committed:
  case CoreTextKind::CompositionBegan:
  case CoreTextKind::CompositionUpdated:
  case CoreTextKind::CompositionCommitted:
  case CoreTextKind::CompositionCancelled:
    return true;
  }
  return false;
}

[[nodiscard]] constexpr EventShapeError validate_event_shape(const InputEvent &event,
                                                             IngressAuthority authority) noexcept {
  if (event.schema_version != kInputEventSchemaVersion) {
    return EventShapeError::UnsupportedSchema;
  }
  if (event.producer.value == 0 || event.producer_sequence == 0 || event.device.value == 0 ||
      event.surface.value == 0 || event.trace.value == 0 || event.capture_time_ns == 0) {
    return EventShapeError::MissingIdentity;
  }
  if (!valid_source(event.source) || !valid_lifecycle(event.lifecycle) ||
      !valid_sample_kind(event.sample_kind)) {
    return EventShapeError::InvalidEnum;
  }
  if (authority != IngressAuthority::PlatformIngress &&
      authority != IngressAuthority::DebugInjection) {
    return EventShapeError::InvalidEnum;
  }
  const bool debug_authority = authority == IngressAuthority::DebugInjection;
  if (debug_authority != (event.source == InputSource::SyntheticDebug)) {
    return EventShapeError::UnauthorizedSource;
  }
  bool touch_event = false;
  switch (event.kind) {
  case EventKind::Key:
  case EventKind::Text:
  case EventKind::Command:
  case EventKind::Focus:
    break;
  case EventKind::Touch:
    touch_event = true;
    break;
  default:
    return EventShapeError::InvalidEnum;
  }
  if (touch_event != (event.lifecycle != Lifecycle::Discrete) ||
      touch_event != (event.stream.value != 0)) {
    return EventShapeError::InvalidStream;
  }
  if (event.lifecycle != Lifecycle::Moved && event.sample_kind != SampleKind::Actual) {
    return EventShapeError::InvalidSampleKind;
  }
  if (event.kind == EventKind::Key) {
    const auto *payload = std::get_if<KeyPayload>(&event.payload);
    if (payload == nullptr) {
      return EventShapeError::PayloadKindMismatch;
    }
    const bool valid_transition = payload->transition == CoreKeyTransition::Down ||
                                  payload->transition == CoreKeyTransition::Up;
    return payload->usage == 0 || !valid_transition || (payload->modifiers & 0xF0U) != 0
             ? EventShapeError::InvalidPayload
             : EventShapeError::None;
  }
  if (event.kind == EventKind::Text) {
    const auto *payload = std::get_if<TextPayload>(&event.payload);
    if (payload == nullptr) {
      return EventShapeError::PayloadKindMismatch;
    }
    const bool composition = payload->kind != CoreTextKind::Committed;
    const bool empty_required = payload->kind == CoreTextKind::CompositionBegan ||
                                payload->kind == CoreTextKind::CompositionCancelled;
    if (!valid_text_kind(payload->kind) || payload->size > payload->bytes.size() ||
        composition != (payload->composition_id != 0) || (empty_required && payload->size != 0) ||
        !valid_utf8({payload->bytes.data(), payload->size})) {
      return EventShapeError::InvalidPayload;
    }
    return EventShapeError::None;
  }
  if (event.kind == EventKind::Touch) {
    const auto *payload = std::get_if<TouchPayload>(&event.payload);
    return payload == nullptr ? EventShapeError::PayloadKindMismatch
                              : (payload->pressure_milli > 1000 ? EventShapeError::InvalidPayload
                                                                : EventShapeError::None);
  }
  if (event.kind == EventKind::Command) {
    const auto *payload = std::get_if<CommandPayload>(&event.payload);
    return payload == nullptr
             ? EventShapeError::PayloadKindMismatch
             : (payload->command == 0 ? EventShapeError::InvalidPayload : EventShapeError::None);
  }
  const auto *payload = std::get_if<FocusPayload>(&event.payload);
  if (payload == nullptr) {
    return EventShapeError::PayloadKindMismatch;
  }
  return payload->previous_responder == payload->next_responder ? EventShapeError::InvalidPayload
                                                                : EventShapeError::None;
}

} // namespace nebula::experimental::input_hosted
