#include "input_hosted/debug_ingress.hpp"
#include "debug_test_support.hpp"
#include "test_support.hpp"

#include <limits>
#include <type_traits>

namespace uos = nebula::experimental::input_hosted;

namespace {

using DebugIngress = uos::DebugInputIngress<4, 1, 2>;
using uos::test::debug_composition;
using uos::test::debug_key;
using uos::test::debug_touch;
using uos::test::valid_config;

template <typename Access>
concept CanMakeDebugQueue = requires { Access::template make_debug_queue<4, 1, 1>(); };

static_assert(!std::is_constructible_v<uos::BoundedInputQueue<4, 1, 1>, uos::IngressAuthority>);
static_assert(!CanMakeDebugQueue<uos::detail::QueueAuthorityAccess>);
static_assert(!std::is_copy_constructible_v<DebugIngress>);
static_assert(!std::is_move_constructible_v<DebugIngress>);

void test_public_queue_cannot_bypass_debug_ingress(uos::test::Context &context) {
  uos::BoundedInputQueue<4, 1, 1> queue;
  uos::InputEvent event{};
  event.producer = {1};
  event.device = {1};
  event.surface = {1};
  event.trace = {1};
  event.capture_time_ns = 1;
  event.source = uos::InputSource::SyntheticDebug;
  event.kind = uos::EventKind::Command;
  event.payload = uos::CommandPayload{99};
  const auto admission = queue.admit(event, 1);
  UOS_CHECK(context, admission.status == uos::QueueAdmissionStatus::Rejected);
  UOS_CHECK(context, admission.error == uos::QueueError::InvalidEvent);
  UOS_CHECK(context, queue.drain().count == 0);
}

void test_open_prerequisites(uos::test::Context &context) {
  auto expect_open_error = [&](uos::DebugSessionConfig config, uos::DebugPolicyError expected) {
    DebugIngress ingress;
    UOS_CHECK(context, ingress.open(config, 100) == expected);
  };

  auto config = valid_config();
  config.development_mode = false;
  expect_open_error(config, uos::DebugPolicyError::DevelopmentModeRequired);
  config = valid_config();
  config.on_device_consent = false;
  expect_open_error(config, uos::DebugPolicyError::ConsentRequired);
  config = valid_config();
  config.external_claims.transport_authenticated = false;
  expect_open_error(config, uos::DebugPolicyError::AuthenticationRequired);
  config = valid_config();
  config.external_claims.device_bound = false;
  expect_open_error(config, uos::DebugPolicyError::DeviceBindingRequired);
  config = valid_config();
  config.external_claims.input_inject_capability = false;
  expect_open_error(config, uos::DebugPolicyError::CapabilityRequired);
  config = valid_config();
  config.event_capabilities = {};
  expect_open_error(config, uos::DebugPolicyError::InvalidConfig);
  config = valid_config();
  config.sequence_floor = std::numeric_limits<std::uint64_t>::max();
  expect_open_error(config, uos::DebugPolicyError::InvalidConfig);
  config = valid_config();
  config.injected_producer = {};
  expect_open_error(config, uos::DebugPolicyError::InvalidConfig);
  config = valid_config();
  config.bound_device = {};
  expect_open_error(config, uos::DebugPolicyError::InvalidConfig);
  config = valid_config();
  config.user_generation = 0;
  expect_open_error(config, uos::DebugPolicyError::InvalidConfig);
  config = valid_config();
  config.surface_generation = 0;
  expect_open_error(config, uos::DebugPolicyError::InvalidConfig);
  config = valid_config();
  config.queue_depth_limit = 5;
  expect_open_error(config, uos::DebugPolicyError::InvalidConfig);

  DebugIngress secure_ingress;
  const auto no_session_reset = secure_ingress.set_surface_secure(true);
  UOS_CHECK(context, !no_session_reset.required());
  UOS_CHECK(context,
            secure_ingress.open(valid_config(), 100) == uos::DebugPolicyError::SecureSurfaceDenied);
}

void test_atomic_authorization_and_derived_bounds(uos::test::Context &context) {
  DebugIngress ingress;
  UOS_CHECK(context, ingress.open(valid_config(), 100) == uos::DebugPolicyError::None);

  const auto accepted = ingress.submit(debug_key(11), 101);
  UOS_CHECK(context, accepted.ok());
  UOS_CHECK(context, accepted.session_id == 1);
  auto drain = ingress.drain(101);
  UOS_CHECK(context, drain.policy_error == uos::DebugPolicyError::None);
  UOS_CHECK(context, drain.session_id == 1);
  UOS_CHECK(context, drain.queue.count == 1);
  const auto &event = drain.queue.events[0].event;
  UOS_CHECK(context, event.source == uos::InputSource::SyntheticDebug);
  UOS_CHECK(context, event.producer == uos::ProducerId{91});
  UOS_CHECK(context, event.device == uos::DeviceId{92});
  UOS_CHECK(context, event.capture_time_ns == 101);

  UOS_CHECK(context,
            ingress.submit(debug_key(11), 101).policy_error == uos::DebugPolicyError::Replay);
  auto wrong_surface = debug_key(12);
  wrong_surface.surface = {8};
  UOS_CHECK(context, ingress.submit(wrong_surface, 101).policy_error ==
                       uos::DebugPolicyError::SurfaceDenied);
  UOS_CHECK(context,
            ingress.submit(debug_composition(12, uos::CoreTextKind::CompositionBegan, 1), 101)
                .policy_error == uos::DebugPolicyError::EventKindDenied);
  auto command = debug_key(12);
  command.kind = uos::EventKind::Command;
  command.payload = uos::CommandPayload{1};
  UOS_CHECK(context,
            ingress.submit(command, 101).policy_error == uos::DebugPolicyError::EventKindDenied);
  auto focus = debug_key(12);
  focus.kind = uos::EventKind::Focus;
  focus.payload = uos::FocusPayload{1, 2};
  UOS_CHECK(context,
            ingress.submit(focus, 101).policy_error == uos::DebugPolicyError::EventKindDenied);
  UOS_CHECK(context, ingress.submit(debug_key(12), 99).policy_error ==
                       uos::DebugPolicyError::TimestampRegression);
  UOS_CHECK(context,
            ingress.submit(debug_key(12), 102).policy_error == uos::DebugPolicyError::InvalidEvent);
  UOS_CHECK(context, ingress.submit(debug_key(12, uos::CoreKeyTransition::Down, 5), 102).ok());

  auto depth_config = valid_config(2);
  depth_config.queue_depth_limit = 1;
  DebugIngress depth_ingress;
  UOS_CHECK(context, depth_ingress.open(depth_config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, depth_ingress.submit(debug_key(11), 101).ok());
  UOS_CHECK(
    context,
    depth_ingress.submit(debug_key(12, uos::CoreKeyTransition::Down, 5), 101).policy_error ==
      uos::DebugPolicyError::QueueLimit);

  auto payload_config = valid_config(3);
  payload_config.payload_limit_bytes = 6;
  DebugIngress payload_ingress;
  UOS_CHECK(context, payload_ingress.open(payload_config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, payload_ingress.submit(debug_key(11), 101).policy_error ==
                       uos::DebugPolicyError::PayloadLimit);
  payload_config.session_id = 5;
  payload_config.payload_limit_bytes = 7;
  DebugIngress exact_payload_ingress;
  UOS_CHECK(context,
            exact_payload_ingress.open(payload_config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, exact_payload_ingress.submit(debug_key(11), 101).ok());

  auto rate_config = valid_config(4);
  rate_config.expiry_time_ns = 2'000'000'100;
  rate_config.events_per_second = 1;
  rate_config.burst = 1;
  DebugIngress rate_ingress;
  UOS_CHECK(context, rate_ingress.open(rate_config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, rate_ingress.submit(debug_key(11), 101).ok());
  static_cast<void>(rate_ingress.drain(101));
  UOS_CHECK(context,
            rate_ingress.submit(debug_key(12, uos::CoreKeyTransition::Up), 101).policy_error ==
              uos::DebugPolicyError::RateLimit);
  UOS_CHECK(context,
            rate_ingress.submit(debug_key(12, uos::CoreKeyTransition::Up), 1'000'000'101).ok());

  auto atomic_config = valid_config(5);
  atomic_config.events_per_second = 1;
  atomic_config.burst = 1;
  DebugIngress atomic_ingress;
  UOS_CHECK(context, atomic_ingress.open(atomic_config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context,
            atomic_ingress.submit(debug_key(11, uos::CoreKeyTransition::Up), 101).policy_error ==
              uos::DebugPolicyError::InvalidEvent);
  UOS_CHECK(context, atomic_ingress.submit(debug_key(12), 101).ok());

  auto projected_config = valid_config(6);
  projected_config.queue_depth_limit = 2;
  DebugIngress projected_ingress;
  UOS_CHECK(context, projected_ingress.open(projected_config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, projected_ingress.submit(debug_touch(11, uos::Lifecycle::Began), 101).ok());
  UOS_CHECK(context,
            projected_ingress
              .submit(debug_touch(12, uos::Lifecycle::Moved, 1, uos::SampleKind::Predicted), 102)
              .ok());
  UOS_CHECK(context, projected_ingress.submit(debug_touch(13, uos::Lifecycle::Moved), 103).ok());
  const auto projected_drain = projected_ingress.drain(103);
  UOS_CHECK(context, projected_drain.queue.count == 2);
  UOS_CHECK(context, projected_drain.queue.events[1].event.sample_kind == uos::SampleKind::Actual);

  auto text_config = valid_config(7);
  text_config.event_capabilities.text = true;
  DebugIngress text_ingress;
  UOS_CHECK(context, text_ingress.open(text_config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(
    context,
    text_ingress.submit(debug_composition(11, uos::CoreTextKind::CompositionBegan, 9), 101).ok());
  UOS_CHECK(
    context,
    text_ingress.submit(debug_composition(12, uos::CoreTextKind::CompositionUpdated, 9), 102).ok());
  UOS_CHECK(
    context,
    text_ingress.submit(debug_composition(13, uos::CoreTextKind::CompositionCommitted, 9), 103)
      .ok());
  UOS_CHECK(context, text_ingress.drain(103).queue.count == 3);
  UOS_CHECK(context, text_ingress.revoke().composition_count == 0);

  auto eviction_config = valid_config(8);
  DebugIngress eviction_ingress;
  UOS_CHECK(context, eviction_ingress.open(eviction_config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, eviction_ingress.submit(debug_touch(11, uos::Lifecycle::Began), 101).ok());
  UOS_CHECK(context, eviction_ingress.submit(debug_touch(12, uos::Lifecycle::Began, 2), 102).ok());
  UOS_CHECK(context,
            eviction_ingress
              .submit(debug_touch(13, uos::Lifecycle::Moved, 2, uos::SampleKind::Predicted), 103)
              .ok());
  UOS_CHECK(context, eviction_ingress.submit(debug_key(14), 104).ok());
  UOS_CHECK(context,
            eviction_ingress.submit(debug_key(15, uos::CoreKeyTransition::Down, 5), 105).ok());
  const auto eviction_drain = eviction_ingress.drain(105);
  UOS_CHECK(context, eviction_drain.queue.count == 4);
  UOS_CHECK(context, eviction_ingress.queue_counters().dropped_predictions == 1);

  DebugIngress prediction_drop_ingress;
  UOS_CHECK(context,
            prediction_drop_ingress.open(valid_config(9), 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context,
            prediction_drop_ingress.submit(debug_touch(11, uos::Lifecycle::Began), 101).ok());
  for (std::uint32_t usage = 4; usage <= 6; ++usage) {
    UOS_CHECK(context,
              prediction_drop_ingress
                .submit(debug_key(8 + usage, uos::CoreKeyTransition::Down, usage), 102 + usage)
                .ok());
  }
  const auto prediction_drop = prediction_drop_ingress.submit(
    debug_touch(15, uos::Lifecycle::Moved, 1, uos::SampleKind::Predicted), 109);
  UOS_CHECK(context, prediction_drop.ok());
  UOS_CHECK(context,
            prediction_drop.queue_admission.status == uos::QueueAdmissionStatus::PredictionDropped);
  UOS_CHECK(context, prediction_drop_ingress.drain(109).queue.count == 4);

  DebugIngress coalescing_ingress;
  UOS_CHECK(context, coalescing_ingress.open(valid_config(10), 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, coalescing_ingress.submit(debug_touch(11, uos::Lifecycle::Began), 101).ok());
  UOS_CHECK(context, coalescing_ingress.submit(debug_key(12), 102).ok());
  UOS_CHECK(context,
            coalescing_ingress.submit(debug_key(13, uos::CoreKeyTransition::Down, 5), 103).ok());
  UOS_CHECK(context, coalescing_ingress.submit(debug_touch(14, uos::Lifecycle::Moved), 104).ok());
  const auto coalesced = coalescing_ingress.submit(debug_touch(15, uos::Lifecycle::Moved), 105);
  UOS_CHECK(context, coalesced.ok());
  UOS_CHECK(context, coalesced.queue_admission.status == uos::QueueAdmissionStatus::Coalesced);
  UOS_CHECK(context, coalescing_ingress.drain(105).queue.count == 4);
}

void test_revocation_discontinuity(uos::test::Context &context) {
  auto config = valid_config(44);
  config.event_capabilities.text = true;
  DebugIngress ingress;
  UOS_CHECK(context, ingress.open(config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, ingress.submit(debug_key(11), 101).ok());
  UOS_CHECK(
    context,
    ingress.submit(debug_composition(12, uos::CoreTextKind::CompositionBegan, 7), 102).ok());
  UOS_CHECK(context, ingress.submit(debug_touch(13, uos::Lifecycle::Began), 103).ok());
  const auto delivered = ingress.drain(103);
  UOS_CHECK(context, delivered.queue.count == 3);
  UOS_CHECK(context, ingress.submit(debug_key(14, uos::CoreKeyTransition::Up, 4, 1), 104).ok());

  const auto reset = ingress.on_device_locked();
  UOS_CHECK(context, reset.required());
  UOS_CHECK(context, reset.reason == uos::DebugRevocationReason::DeviceLocked);
  UOS_CHECK(context, reset.session_id == 44);
  UOS_CHECK(context, reset.producer == uos::ProducerId{91});
  UOS_CHECK(context, reset.device == uos::DeviceId{92});
  UOS_CHECK(context, reset.surface == uos::SurfaceId{7});
  UOS_CHECK(context, reset.user_generation == 5);
  UOS_CHECK(context, reset.surface_generation == 6);
  UOS_CHECK(context, reset.pressed_key_count == 1);
  UOS_CHECK(context, reset.composition_count == 1);
  UOS_CHECK(context, reset.active_stream_count == 1);
  UOS_CHECK(context, reset.discarded_queued_events == 1);
  UOS_CHECK(context, ingress.queue_counters().discarded_on_discontinuity_reset == 1);
  const auto revoked_drain = ingress.drain(105);
  UOS_CHECK(context, revoked_drain.policy_error == uos::DebugPolicyError::Revoked);
  UOS_CHECK(context, revoked_drain.queue.count == 0);

  DebugIngress secure_transition;
  UOS_CHECK(context, secure_transition.open(valid_config(45), 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, secure_transition.submit(debug_touch(11, uos::Lifecycle::Began), 101).ok());
  static_cast<void>(secure_transition.drain(101));
  const auto secure_reset = secure_transition.set_surface_secure(true);
  UOS_CHECK(context, secure_reset.reason == uos::DebugRevocationReason::SurfaceSecured);
  UOS_CHECK(context, secure_reset.active_stream_count == 1);

  DebugIngress submit_expired;
  auto expiry_config = valid_config(46);
  expiry_config.expiry_time_ns = 200;
  UOS_CHECK(context, submit_expired.open(expiry_config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, submit_expired.submit(debug_key(11), 101).ok());
  static_cast<void>(submit_expired.drain(101));
  const auto submit_expiry = submit_expired.submit(debug_key(12, uos::CoreKeyTransition::Up), 200);
  UOS_CHECK(context, submit_expiry.policy_error == uos::DebugPolicyError::Expired);
  UOS_CHECK(context, submit_expiry.reset.reason == uos::DebugRevocationReason::Expired);
  UOS_CHECK(context, submit_expiry.reset.pressed_key_count == 1);

  DebugIngress idle_expired;
  expiry_config.session_id = 47;
  UOS_CHECK(context, idle_expired.open(expiry_config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, idle_expired.submit(debug_key(11), 101).ok());
  const auto expiry = idle_expired.tick(200);
  UOS_CHECK(context, expiry.error == uos::DebugPolicyError::Expired);
  UOS_CHECK(context, !expiry.active);
  UOS_CHECK(context, expiry.reset.reason == uos::DebugRevocationReason::Expired);
  UOS_CHECK(context, expiry.reset.pressed_key_count == 0);
  UOS_CHECK(context, expiry.reset.discarded_queued_events == 1);

  DebugIngress drain_expired;
  expiry_config.session_id = 48;
  UOS_CHECK(context, drain_expired.open(expiry_config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, drain_expired.submit(debug_key(11), 101).ok());
  const auto expired_drain = drain_expired.drain(200);
  UOS_CHECK(context, expired_drain.policy_error == uos::DebugPolicyError::Expired);
  UOS_CHECK(context, expired_drain.queue.count == 0);
  UOS_CHECK(context, expired_drain.reset.reason == uos::DebugRevocationReason::Expired);
  UOS_CHECK(context, expired_drain.reset.pressed_key_count == 0);
  UOS_CHECK(context, expired_drain.reset.discarded_queued_events == 1);
  UOS_CHECK(context,
            drain_expired.open(valid_config(49), 200) == uos::DebugPolicyError::ResetPending);
  UOS_CHECK(context, drain_expired.acknowledge_reset(48) == uos::DebugPolicyError::None);
  UOS_CHECK(context, drain_expired.open(valid_config(49), 200) == uos::DebugPolicyError::None);

  DebugIngress full_queue;
  UOS_CHECK(context, full_queue.open(valid_config(50), 100) == uos::DebugPolicyError::None);
  for (std::uint32_t usage = 1; usage <= 4; ++usage) {
    UOS_CHECK(
      context,
      full_queue.submit(debug_key(10 + usage, uos::CoreKeyTransition::Down, usage), 100 + usage)
        .ok());
  }
  const auto over_limit = full_queue.submit(debug_key(15, uos::CoreKeyTransition::Down, 5), 105);
  UOS_CHECK(context, over_limit.policy_error == uos::DebugPolicyError::QueueLimit);
  UOS_CHECK(context, !over_limit.reset.required());
  UOS_CHECK(context, full_queue.drain(105).queue.count == 4);
}

void test_typed_revocation_and_session_history(uos::test::Context &context) {
  DebugIngress transport;
  UOS_CHECK(context, transport.open(valid_config(50), 100) == uos::DebugPolicyError::None);
  const auto transport_reset = transport.on_transport_closed();
  UOS_CHECK(context, transport_reset.reason == uos::DebugRevocationReason::TransportClosed);
  UOS_CHECK(context, transport.open(valid_config(51), 100) == uos::DebugPolicyError::ResetPending);
  UOS_CHECK(context,
            transport.acknowledge_reset(51) == uos::DebugPolicyError::ResetAcknowledgementMismatch);
  UOS_CHECK(context, transport.acknowledge_reset(50) == uos::DebugPolicyError::None);
  UOS_CHECK(context, transport.open(valid_config(51), 100) == uos::DebugPolicyError::None);
  const auto user_reset = transport.on_user_switched();
  UOS_CHECK(context, user_reset.reason == uos::DebugRevocationReason::UserSwitched);
  UOS_CHECK(context, transport.acknowledge_reset(51) == uos::DebugPolicyError::None);
  UOS_CHECK(context, transport.open(valid_config(52), 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, !transport.on_surface_destroyed({8}).required());
  UOS_CHECK(context, transport.on_surface_destroyed({7}).reason ==
                       uos::DebugRevocationReason::SurfaceDestroyed);

  DebugIngress local_controls;
  UOS_CHECK(context, local_controls.open(valid_config(60), 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, local_controls.on_development_mode_disabled().reason ==
                       uos::DebugRevocationReason::DevelopmentModeDisabled);
  UOS_CHECK(context, local_controls.acknowledge_reset(60) == uos::DebugPolicyError::None);
  UOS_CHECK(context, local_controls.open(valid_config(61), 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, local_controls.on_consent_withdrawn().reason ==
                       uos::DebugRevocationReason::ConsentWithdrawn);

  DebugIngress history;
  for (std::size_t index = 0; index < uos::kMaxDebugSessionHistory; ++index) {
    UOS_CHECK(context, history.open(valid_config(index + 1), 100) == uos::DebugPolicyError::None);
    const auto reset = history.revoke();
    UOS_CHECK(context, reset.reason == uos::DebugRevocationReason::Explicit);
    UOS_CHECK(context, history.acknowledge_reset(index + 1) == uos::DebugPolicyError::None);
  }
  UOS_CHECK(context, history.open(valid_config(1), 100) == uos::DebugPolicyError::SessionIdReuse);
  UOS_CHECK(context,
            history.open(valid_config(1'000), 100) == uos::DebugPolicyError::SessionHistoryLimit);
}

} // namespace

int main() {
  uos::test::Context context;
  test_public_queue_cannot_bypass_debug_ingress(context);
  test_open_prerequisites(context);
  test_atomic_authorization_and_derived_bounds(context);
  test_revocation_discontinuity(context);
  test_typed_revocation_and_session_history(context);
  return context.result();
}
