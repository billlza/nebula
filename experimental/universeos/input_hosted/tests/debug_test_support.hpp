#pragma once

#include "input_hosted/debug_ingress.hpp"

#include <cstdint>

namespace nebula::experimental::input_hosted::test {

inline DebugSessionConfig valid_config(std::uint64_t session_id = 1) {
  DebugSessionConfig config{};
  config.session_id = session_id;
  config.allowed_surface = {7};
  config.issued_time_ns = 100;
  config.expiry_time_ns = 1'000'000'100;
  config.sequence_floor = 10;
  config.events_per_second = 10;
  config.burst = 10;
  config.payload_limit_bytes = 128;
  config.queue_depth_limit = 4;
  config.development_mode = true;
  config.on_device_consent = true;
  config.external_claims = {true, true, true};
  config.event_capabilities = {true, true, false};
  config.injected_producer = {91};
  config.bound_device = {92};
  config.user_generation = 5;
  config.surface_generation = 6;
  return config;
}

inline InputEvent debug_key(std::uint64_t sequence,
                            CoreKeyTransition transition = CoreKeyTransition::Down,
                            std::uint32_t usage = 4, std::uint8_t modifiers = 0) {
  InputEvent event{};
  event.producer = {1};
  event.producer_sequence = sequence;
  event.device = {2};
  event.surface = {7};
  event.trace = {3 + sequence};
  event.capture_time_ns = 1;
  event.source = InputSource::Physical;
  event.kind = EventKind::Key;
  event.payload = KeyPayload{usage, modifiers, transition, false};
  return event;
}

inline InputEvent debug_touch(std::uint64_t sequence, Lifecycle lifecycle, std::uint64_t stream = 1,
                              SampleKind sample_kind = SampleKind::Actual) {
  InputEvent event = debug_key(sequence);
  event.kind = EventKind::Touch;
  event.stream = {stream};
  event.lifecycle = lifecycle;
  event.sample_kind = sample_kind;
  event.payload = TouchPayload{10, 20, 500};
  return event;
}

inline InputEvent debug_composition(std::uint64_t sequence, CoreTextKind kind,
                                    std::uint64_t composition_id) {
  InputEvent event = debug_key(sequence);
  event.kind = EventKind::Text;
  TextPayload text{};
  text.kind = kind;
  text.composition_id = composition_id;
  event.payload = text;
  return event;
}

} // namespace nebula::experimental::input_hosted::test
