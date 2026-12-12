#include "input_hosted/bounded_queue.hpp"
#include "test_support.hpp"

#include <cstdint>

namespace uos = nebula::experimental::input_hosted;

namespace {

uos::InputEvent key_event(std::uint64_t sequence, std::uint64_t capture,
                          uos::ProducerId producer = {1},
                          uos::InputSource source = uos::InputSource::Physical) {
  uos::InputEvent event{};
  event.producer = producer;
  event.producer_sequence = sequence;
  event.device = {1};
  event.surface = {1};
  event.trace = {100 + sequence + producer.value};
  event.capture_time_ns = capture;
  event.source = source;
  event.kind = uos::EventKind::Key;
  event.payload = uos::KeyPayload{4, 0, uos::CoreKeyTransition::Down, false};
  return event;
}

uos::InputEvent touch_event(std::uint64_t sequence, std::uint64_t capture, uos::Lifecycle lifecycle,
                            uos::SampleKind kind = uos::SampleKind::Actual,
                            uos::StreamId stream = {1}) {
  uos::InputEvent event = key_event(sequence, capture);
  event.trace = {1'000 + sequence};
  event.stream = stream;
  event.kind = uos::EventKind::Touch;
  event.lifecycle = lifecycle;
  event.sample_kind = kind;
  event.payload = uos::TouchPayload{10, 20, 500};
  return event;
}

void test_tagged_schema_and_closed_enums(uos::test::Context &context) {
  const uos::InputEvent valid = key_event(1, 10);
  UOS_CHECK(context, uos::validate_event_shape(valid, uos::IngressAuthority::PlatformIngress) ==
                       uos::EventShapeError::None);

  uos::InputEvent mismatch = valid;
  mismatch.kind = uos::EventKind::Command;
  UOS_CHECK(context, uos::validate_event_shape(mismatch, uos::IngressAuthority::PlatformIngress) ==
                       uos::EventShapeError::PayloadKindMismatch);

  uos::InputEvent unknown = valid;
  unknown.kind = static_cast<uos::EventKind>(255);
  UOS_CHECK(context, uos::validate_event_shape(unknown, uos::IngressAuthority::PlatformIngress) ==
                       uos::EventShapeError::InvalidEnum);
  unknown = valid;
  unknown.source = static_cast<uos::InputSource>(255);
  UOS_CHECK(context, uos::validate_event_shape(unknown, uos::IngressAuthority::PlatformIngress) ==
                       uos::EventShapeError::InvalidEnum);
  unknown = valid;
  unknown.lifecycle = static_cast<uos::Lifecycle>(255);
  UOS_CHECK(context, uos::validate_event_shape(unknown, uos::IngressAuthority::PlatformIngress) ==
                       uos::EventShapeError::InvalidEnum);
  unknown = valid;
  unknown.sample_kind = static_cast<uos::SampleKind>(255);
  UOS_CHECK(context, uos::validate_event_shape(unknown, uos::IngressAuthority::PlatformIngress) ==
                       uos::EventShapeError::InvalidEnum);
  UOS_CHECK(context, uos::validate_event_shape(valid, static_cast<uos::IngressAuthority>(255)) ==
                       uos::EventShapeError::InvalidEnum);

  unknown = valid;
  unknown.payload = uos::KeyPayload{4, 0, static_cast<uos::CoreKeyTransition>(255), false};
  UOS_CHECK(context, uos::validate_event_shape(unknown, uos::IngressAuthority::PlatformIngress) ==
                       uos::EventShapeError::InvalidPayload);

  uos::InputEvent text = valid;
  text.kind = uos::EventKind::Text;
  uos::TextPayload invalid_text{};
  invalid_text.size = 2;
  invalid_text.bytes[0] = static_cast<char>(0xC0);
  invalid_text.bytes[1] = static_cast<char>(0xAF);
  text.payload = invalid_text;
  UOS_CHECK(context, uos::validate_event_shape(text, uos::IngressAuthority::PlatformIngress) ==
                       uos::EventShapeError::InvalidPayload);
  invalid_text = {};
  invalid_text.kind = static_cast<uos::CoreTextKind>(255);
  invalid_text.composition_id = 1;
  text.payload = invalid_text;
  UOS_CHECK(context, uos::validate_event_shape(text, uos::IngressAuthority::PlatformIngress) ==
                       uos::EventShapeError::InvalidPayload);

  uos::InputEvent debug = valid;
  debug.source = uos::InputSource::SyntheticDebug;
  UOS_CHECK(context, uos::validate_event_shape(debug, uos::IngressAuthority::PlatformIngress) ==
                       uos::EventShapeError::UnauthorizedSource);
  UOS_CHECK(context, uos::validate_event_shape(debug, uos::IngressAuthority::DebugInjection) ==
                       uos::EventShapeError::None);
  UOS_CHECK(context, uos::validate_event_shape(valid, uos::IngressAuthority::DebugInjection) ==
                       uos::EventShapeError::UnauthorizedSource);
}

void test_caller_owned_drain_storage_is_reusable(uos::test::Context &context) {
  uos::BoundedInputQueue<4, 1, 1> queue;
  uos::QueueDrain<4, 1> drain{};
  UOS_CHECK(context, queue.admit(key_event(1, 10), 10).error == uos::QueueError::None);
  queue.drain_into(drain);
  UOS_CHECK(context, drain.count == 1);
  UOS_CHECK(context, drain.events[0].event.producer_sequence == 1);

  UOS_CHECK(context, queue.admit(key_event(2, 20), 20).error == uos::QueueError::None);
  queue.drain_into(drain);
  UOS_CHECK(context, drain.count == 1);
  UOS_CHECK(context, drain.events[0].event.producer_sequence == 2);
  queue.drain_into(drain);
  UOS_CHECK(context, drain.count == 0);
  UOS_CHECK(context, drain.cancelled_stream_count == 0);

  uos::BoundedInputQueue<2, 1, 1> discontinuous;
  UOS_CHECK(context, discontinuous.admit(touch_event(1, 30, uos::Lifecycle::Began), 30).error ==
                       uos::QueueError::None);
  UOS_CHECK(context, discontinuous.admit(key_event(2, 31), 31).error == uos::QueueError::None);
  UOS_CHECK(context, discontinuous.admit(touch_event(3, 32, uos::Lifecycle::Ended), 32).error ==
                       uos::QueueError::Overflow);
  uos::QueueDrain<2, 1> discontinuity{};
  discontinuous.drain_into(discontinuity);
  UOS_CHECK(context, discontinuity.discontinuity);
  UOS_CHECK(context, discontinuity.cancelled_stream_count == 1);
  discontinuous.drain_into(discontinuity);
  UOS_CHECK(context, !discontinuity.discontinuity);
  UOS_CHECK(context, discontinuity.count == 0);
  UOS_CHECK(context, discontinuity.cancelled_stream_count == 0);
}

void test_coalescing_and_prediction_policy(uos::test::Context &context) {
  uos::BoundedInputQueue<4, 2, 2> queue;
  UOS_CHECK(context, queue.admit(touch_event(1, 10, uos::Lifecycle::Began), 100).status ==
                       uos::QueueAdmissionStatus::Enqueued);
  UOS_CHECK(context, queue.admit(touch_event(2, 20, uos::Lifecycle::Moved), 100).status ==
                       uos::QueueAdmissionStatus::Enqueued);
  UOS_CHECK(context, queue.admit(touch_event(3, 30, uos::Lifecycle::Moved), 100).status ==
                       uos::QueueAdmissionStatus::Coalesced);
  const auto drain = queue.drain();
  UOS_CHECK(context, drain.count == 2);
  UOS_CHECK(context, drain.events[1].event.capture_time_ns == 30);
  UOS_CHECK(context, drain.events[1].first_capture_time_ns == 20);
  UOS_CHECK(context, drain.events[1].coalesced_samples == 1);

  UOS_CHECK(context, queue.admit(touch_event(4, 40, uos::Lifecycle::Ended), 100).error ==
                       uos::QueueError::None);

  uos::BoundedInputQueue<2, 1, 1> prediction_queue;
  UOS_CHECK(context, prediction_queue.admit(touch_event(1, 10, uos::Lifecycle::Began), 100).error ==
                       uos::QueueError::None);
  UOS_CHECK(context,
            prediction_queue
                .admit(touch_event(2, 20, uos::Lifecycle::Moved, uos::SampleKind::Predicted), 100)
                .status == uos::QueueAdmissionStatus::Enqueued);
  UOS_CHECK(context,
            prediction_queue.admit(touch_event(3, 30, uos::Lifecycle::Moved), 100).status ==
              uos::QueueAdmissionStatus::Enqueued);
  UOS_CHECK(context,
            prediction_queue
                .admit(touch_event(4, 40, uos::Lifecycle::Moved, uos::SampleKind::Predicted), 100)
                .status == uos::QueueAdmissionStatus::PredictionDropped);
  UOS_CHECK(context, prediction_queue.counters().dropped_predictions == 2);

  uos::BoundedInputQueue<4, 2, 1> ordered;
  UOS_CHECK(context, ordered.admit(touch_event(1, 10, uos::Lifecycle::Began), 100).error ==
                       uos::QueueError::None);
  UOS_CHECK(context, ordered.admit(touch_event(2, 20, uos::Lifecycle::Moved), 100).error ==
                       uos::QueueError::None);
  UOS_CHECK(context, ordered.admit(key_event(1, 21, {2}), 100).error == uos::QueueError::None);
  UOS_CHECK(context, ordered.admit(touch_event(3, 30, uos::Lifecycle::Moved), 100).status ==
                       uos::QueueAdmissionStatus::Enqueued);
  const auto ordered_drain = ordered.drain();
  UOS_CHECK(context, ordered_drain.count == 4);
  UOS_CHECK(context, ordered_drain.events[1].event.capture_time_ns == 20);
  UOS_CHECK(context, ordered_drain.events[2].event.kind == uos::EventKind::Key);
  UOS_CHECK(context, ordered_drain.events[3].event.capture_time_ns == 30);

  uos::BoundedInputQueue<4, 1, 1> historical;
  UOS_CHECK(context, historical.admit(touch_event(1, 10, uos::Lifecycle::Began), 100).error ==
                       uos::QueueError::None);
  UOS_CHECK(
    context,
    historical
        .admit(touch_event(2, 20, uos::Lifecycle::Moved, uos::SampleKind::CoalescedActual), 100)
        .status == uos::QueueAdmissionStatus::Enqueued);
  UOS_CHECK(context, historical.admit(touch_event(3, 30, uos::Lifecycle::Moved), 100).status ==
                       uos::QueueAdmissionStatus::Enqueued);
  UOS_CHECK(context, historical.drain().count == 3);

  uos::BoundedInputQueue<4, 1, 1> presentation_only;
  UOS_CHECK(context,
            presentation_only.admit(touch_event(1, 10, uos::Lifecycle::Began), 100).error ==
              uos::QueueError::None);
  UOS_CHECK(context,
            presentation_only
                .admit(touch_event(2, 30, uos::Lifecycle::Moved, uos::SampleKind::Predicted), 100)
                .error == uos::QueueError::None);
  UOS_CHECK(context,
            presentation_only.admit(touch_event(3, 20, uos::Lifecycle::Moved), 100).error ==
              uos::QueueError::None);
  const auto presentation_drain = presentation_only.drain();
  UOS_CHECK(context, presentation_drain.count == 2);
  UOS_CHECK(context, presentation_drain.events[1].event.capture_time_ns == 20);
  UOS_CHECK(context, presentation_only.counters().dropped_predictions == 1);

  uos::BoundedInputQueue<4, 1, 2> wrapped;
  UOS_CHECK(context, wrapped.admit(touch_event(1, 10, uos::Lifecycle::Began), 100).error ==
                       uos::QueueError::None);
  UOS_CHECK(
    context,
    wrapped.admit(touch_event(2, 11, uos::Lifecycle::Began, uos::SampleKind::Actual, {2}), 100)
        .error == uos::QueueError::None);
  static_cast<void>(wrapped.drain());
  UOS_CHECK(
    context,
    wrapped.admit(touch_event(3, 50, uos::Lifecycle::Moved, uos::SampleKind::Predicted), 100)
        .error == uos::QueueError::None);
  UOS_CHECK(
    context,
    wrapped.admit(touch_event(4, 20, uos::Lifecycle::Moved, uos::SampleKind::Actual, {2}), 100)
        .error == uos::QueueError::None);
  UOS_CHECK(
    context,
    wrapped.admit(touch_event(5, 60, uos::Lifecycle::Moved, uos::SampleKind::Predicted), 100)
        .error == uos::QueueError::None);
  UOS_CHECK(context, wrapped.admit(touch_event(6, 30, uos::Lifecycle::Moved), 100).error ==
                       uos::QueueError::None);
  const auto wrapped_drain = wrapped.drain();
  UOS_CHECK(context, wrapped_drain.count == 2);
  UOS_CHECK(context, wrapped_drain.events[0].event.stream == uos::StreamId{2});
  UOS_CHECK(context, wrapped_drain.events[1].event.stream == uos::StreamId{1});
  UOS_CHECK(context, wrapped.counters().dropped_predictions == 2);

  uos::BoundedInputQueue<4, 1, 1> exposed_move;
  UOS_CHECK(context, exposed_move.admit(touch_event(1, 10, uos::Lifecycle::Began), 100).error ==
                       uos::QueueError::None);
  UOS_CHECK(context, exposed_move.admit(touch_event(2, 20, uos::Lifecycle::Moved), 100).error ==
                       uos::QueueError::None);
  UOS_CHECK(
    context,
    exposed_move.admit(touch_event(3, 40, uos::Lifecycle::Moved, uos::SampleKind::Predicted), 100)
        .error == uos::QueueError::None);
  UOS_CHECK(context, exposed_move.admit(touch_event(4, 30, uos::Lifecycle::Moved), 100).status ==
                       uos::QueueAdmissionStatus::Coalesced);
  const auto exposed_drain = exposed_move.drain();
  UOS_CHECK(context, exposed_drain.count == 2);
  UOS_CHECK(context, exposed_drain.events[1].first_capture_time_ns == 20);
  UOS_CHECK(context, exposed_drain.events[1].coalesced_samples == 1);

  uos::BoundedInputQueue<4, 1, 1> rejected_actual;
  UOS_CHECK(context, rejected_actual.admit(touch_event(1, 10, uos::Lifecycle::Began), 100).error ==
                       uos::QueueError::None);
  static_cast<void>(rejected_actual.drain());
  UOS_CHECK(context,
            rejected_actual
                .admit(touch_event(2, 30, uos::Lifecycle::Moved, uos::SampleKind::Predicted), 100)
                .error == uos::QueueError::None);
  UOS_CHECK(context, rejected_actual.admit(touch_event(2, 20, uos::Lifecycle::Moved), 100).error ==
                       uos::QueueError::SequenceReplay);
  const auto rejected_drain = rejected_actual.drain();
  UOS_CHECK(context, rejected_drain.count == 1);
  UOS_CHECK(context, rejected_drain.events[0].event.sample_kind == uos::SampleKind::Predicted);
}

void test_overflow_cancellation_and_limits(uos::test::Context &context) {
  uos::BoundedInputQueue<2, 2, 1> queue;
  UOS_CHECK(context, queue.admit(touch_event(1, 10, uos::Lifecycle::Began), 100).error ==
                       uos::QueueError::None);
  UOS_CHECK(context, queue.admit(key_event(1, 11, {2}), 100).error == uos::QueueError::None);
  const auto overflow = queue.admit(touch_event(2, 12, uos::Lifecycle::Ended), 100);
  UOS_CHECK(context, overflow.error == uos::QueueError::Overflow);
  UOS_CHECK(context, overflow.cancelled_streams == 1);
  UOS_CHECK(context, queue.awaiting_discontinuity());
  UOS_CHECK(context, queue.admit(touch_event(2, 12, uos::Lifecycle::Ended), 100).error ==
                       uos::QueueError::AwaitingDiscontinuity);
  const auto discontinuity = queue.drain();
  UOS_CHECK(context, discontinuity.discontinuity);
  UOS_CHECK(context, discontinuity.cancelled_stream_count == 1);
  UOS_CHECK(context, discontinuity.cancelled_stream_ids[0] == uos::StreamId{1});
  UOS_CHECK(context, discontinuity.count == 0);
  UOS_CHECK(context, queue.admit(touch_event(2, 13, uos::Lifecycle::Moved), 100).error ==
                       uos::QueueError::LifecycleViolation);
  UOS_CHECK(context, queue.admit(touch_event(2, 13, uos::Lifecycle::Began), 100).error ==
                       uos::QueueError::None);
  UOS_CHECK(context, queue.counters().overflows == 1);
  UOS_CHECK(context, queue.counters().dropped_on_overflow == 2);

  uos::BoundedInputQueue<3, 2, 2> multi_stream;
  UOS_CHECK(context, multi_stream.admit(touch_event(1, 10, uos::Lifecycle::Began), 100).error ==
                       uos::QueueError::None);
  UOS_CHECK(
    context,
    multi_stream.admit(touch_event(2, 20, uos::Lifecycle::Began, uos::SampleKind::Actual, {2}), 100)
        .error == uos::QueueError::None);
  UOS_CHECK(context, multi_stream.admit(key_event(1, 21, {2}), 100).error == uos::QueueError::None);
  UOS_CHECK(context, multi_stream.admit(touch_event(3, 30, uos::Lifecycle::Ended), 100).error ==
                       uos::QueueError::Overflow);
  const auto multi_discontinuity = multi_stream.drain();
  UOS_CHECK(context, multi_discontinuity.cancelled_stream_count == 2);
  UOS_CHECK(context, multi_discontinuity.cancelled_stream_ids[0] == uos::StreamId{1});
  UOS_CHECK(context, multi_discontinuity.cancelled_stream_ids[1] == uos::StreamId{2});

  uos::BoundedInputQueue<4, 1, 1> limited;
  UOS_CHECK(context, limited.admit(key_event(1, 10), 100).error == uos::QueueError::None);
  UOS_CHECK(context,
            limited.admit(key_event(1, 11, {2}), 100).error == uos::QueueError::ProducerLimit);
  UOS_CHECK(context, limited.admit(key_event(1, 10), 100).error == uos::QueueError::SequenceReplay);
  UOS_CHECK(context,
            limited.admit(key_event(2, 9), 100).error == uos::QueueError::CaptureTimeRegression);

  uos::BoundedInputQueue<4, 1, 1> stream_limited;
  UOS_CHECK(context, stream_limited.admit(touch_event(1, 10, uos::Lifecycle::Began), 100).error ==
                       uos::QueueError::None);
  UOS_CHECK(context,
            stream_limited
                .admit(touch_event(2, 20, uos::Lifecycle::Began, uos::SampleKind::Actual, {2}), 100)
                .error == uos::QueueError::StreamLimit);
  static_cast<void>(stream_limited.drain());
  UOS_CHECK(context, stream_limited.admit(touch_event(2, 20, uos::Lifecycle::Ended), 100).error ==
                       uos::QueueError::None);
  static_cast<void>(stream_limited.drain());
  UOS_CHECK(context,
            stream_limited
                .admit(touch_event(3, 30, uos::Lifecycle::Began, uos::SampleKind::Actual, {2}), 100)
                .error == uos::QueueError::None);
}

} // namespace

int main() {
  uos::test::Context context;
  test_tagged_schema_and_closed_enums(context);
  test_caller_owned_drain_storage_is_reusable(context);
  test_coalescing_and_prediction_policy(context);
  test_overflow_cancellation_and_limits(context);
  return context.result();
}
