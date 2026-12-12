#include "debug_test_support.hpp"
#include "input_hosted/debug_ingress.hpp"
#include "test_support.hpp"

namespace uos = nebula::experimental::input_hosted;

namespace {

using DebugIngress = uos::DebugInputIngress<4, 1, 1>;
using DebugDrain = uos::DebugAuthorizedDrain<4, 1>;

constexpr std::size_t kLargeStreamProfile = 4'096;

void test_debug_drain_clears_reused_metadata(uos::test::Context &context) {
  DebugIngress ingress;
  auto config = uos::test::valid_config(80);
  config.expiry_time_ns = 200;
  UOS_CHECK(context, ingress.open(config, 100) == uos::DebugPolicyError::None);
  UOS_CHECK(context, ingress.submit(uos::test::debug_key(11), 101).ok());

  DebugDrain drain{};
  ingress.drain_into(102, drain);
  UOS_CHECK(context, drain.policy_error == uos::DebugPolicyError::None);
  UOS_CHECK(context, drain.queue.count == 1);
  UOS_CHECK(context, !drain.reset.required());

  ingress.drain_into(200, drain);
  UOS_CHECK(context, drain.policy_error == uos::DebugPolicyError::Expired);
  UOS_CHECK(context, drain.queue.count == 0);
  UOS_CHECK(context, drain.reset.reason == uos::DebugRevocationReason::Expired);
  UOS_CHECK(context, drain.reset.pressed_key_count == 1);
  UOS_CHECK(context, ingress.acknowledge_reset(80) == uos::DebugPolicyError::None);

  auto next_config = uos::test::valid_config(81);
  UOS_CHECK(context, ingress.open(next_config, 200) == uos::DebugPolicyError::None);
  UOS_CHECK(context, ingress.submit(uos::test::debug_key(11), 201).ok());
  ingress.drain_into(202, drain);
  UOS_CHECK(context, drain.policy_error == uos::DebugPolicyError::None);
  UOS_CHECK(context, drain.queue.count == 1);
  UOS_CHECK(context, !drain.reset.required());
}

void test_sparse_drain_touches_only_active_stream_prefixes(uos::test::Context &context) {
  uos::BoundedInputQueue<2, 1, kLargeStreamProfile> queue;
  uos::QueueDrain<2, kLargeStreamProfile> drain{};
  drain.cancelled_stream_ids.back() = {9'999};

  queue.drain_into(drain);
  UOS_CHECK(context, drain.count == 0);
  UOS_CHECK(context, drain.cancelled_stream_count == 0);
  UOS_CHECK(context, drain.cancelled_stream_ids.back() == uos::StreamId{9'999});
}

void test_large_debug_drain_reuse_clears_only_prior_reset_prefix(uos::test::Context &context) {
  using LargeIngress = uos::DebugInputIngress<4, 1, kLargeStreamProfile>;
  using LargeDrain = uos::DebugAuthorizedDrain<4, kLargeStreamProfile>;

  LargeIngress ingress;
  UOS_CHECK(context, ingress.open(uos::test::valid_config(82), 100) == uos::DebugPolicyError::None);

  LargeDrain drain{};
  drain.reset.session_id = 777;
  drain.reset.reason = uos::DebugRevocationReason::Explicit;
  drain.reset.pressed_keys[0] = {4, 3};
  drain.reset.pressed_key_count = 1;
  drain.reset.composition_ids[0] = 88;
  drain.reset.composition_count = 1;
  drain.reset.active_streams[0] = {99};
  drain.reset.active_streams.back() = {9'999};
  drain.reset.active_stream_count = 1;
  drain.reset.discarded_queued_events = 5;

  ingress.drain_into(101, drain);
  UOS_CHECK(context, drain.policy_error == uos::DebugPolicyError::None);
  UOS_CHECK(context, !drain.reset.required());
  UOS_CHECK(context, drain.reset.session_id == 0);
  UOS_CHECK(context, drain.reset.pressed_key_count == 0);
  UOS_CHECK(context, drain.reset.pressed_keys[0].usage == 0);
  UOS_CHECK(context, drain.reset.composition_count == 0);
  UOS_CHECK(context, drain.reset.composition_ids[0] == 0);
  UOS_CHECK(context, drain.reset.active_stream_count == 0);
  UOS_CHECK(context, drain.reset.active_streams[0] == uos::StreamId{});
  UOS_CHECK(context, drain.reset.active_streams.back() == uos::StreamId{9'999});
  UOS_CHECK(context, drain.reset.discarded_queued_events == 0);

  ingress.drain_into(102, drain);
  UOS_CHECK(context, drain.queue.count == 0);
  UOS_CHECK(context, !drain.reset.required());
  UOS_CHECK(context, drain.reset.active_stream_count == 0);
  UOS_CHECK(context, drain.reset.active_streams.back() == uos::StreamId{9'999});
}

void test_large_submit_reuses_storage_and_clears_error_state(uos::test::Context &context) {
  using LargeIngress = uos::DebugInputIngress<4, 1, kLargeStreamProfile>;
  using LargeAdmission = uos::DebugIngressAdmission<kLargeStreamProfile>;

  LargeIngress ingress;
  LargeAdmission admission{};
  admission.policy_error = uos::DebugPolicyError::Expired;
  admission.shape_error = uos::EventShapeError::InvalidEnum;
  admission.queue_admission = {uos::QueueAdmissionStatus::Enqueued, uos::QueueError::Overflow, 99,
                               7};
  admission.session_id = 999;
  admission.reset.session_id = 999;
  admission.reset.reason = uos::DebugRevocationReason::Explicit;
  admission.reset.active_streams[0] = {88};
  admission.reset.active_streams.back() = {9'999};
  admission.reset.active_stream_count = 1;

  ingress.submit_into(uos::test::debug_key(11), 101, admission);
  UOS_CHECK(context, admission.policy_error == uos::DebugPolicyError::Inactive);
  UOS_CHECK(context, admission.shape_error == uos::EventShapeError::None);
  UOS_CHECK(context, admission.queue_admission.status == uos::QueueAdmissionStatus::Rejected);
  UOS_CHECK(context, admission.queue_admission.error == uos::QueueError::None);
  UOS_CHECK(context, admission.queue_admission.event_id == 0);
  UOS_CHECK(context, admission.queue_admission.cancelled_streams == 0);
  UOS_CHECK(context, admission.session_id == 0);
  UOS_CHECK(context, !admission.reset.required());
  UOS_CHECK(context, admission.reset.session_id == 0);
  UOS_CHECK(context, admission.reset.active_stream_count == 0);
  UOS_CHECK(context, admission.reset.active_streams[0] == uos::StreamId{});
  UOS_CHECK(context, admission.reset.active_streams.back() == uos::StreamId{9'999});

  UOS_CHECK(context, ingress.open(uos::test::valid_config(83), 100) == uos::DebugPolicyError::None);
  ingress.submit_into(uos::test::debug_key(11), 101, admission);
  UOS_CHECK(context, admission.ok());
  UOS_CHECK(context, admission.session_id == 83);

  auto invalid = uos::test::debug_key(12);
  invalid.trace = {};
  ingress.submit_into(invalid, 102, admission);
  UOS_CHECK(context, admission.policy_error == uos::DebugPolicyError::InvalidEvent);
  UOS_CHECK(context, admission.shape_error == uos::EventShapeError::MissingIdentity);
  UOS_CHECK(context, admission.queue_admission.status == uos::QueueAdmissionStatus::Rejected);
  UOS_CHECK(context, admission.queue_admission.event_id == 0);
  UOS_CHECK(context,
            ingress.submit(uos::test::debug_key(12, uos::CoreKeyTransition::Down, 5), 102).ok());
}

void test_large_tick_reuses_storage_and_clears_reset_prefix(uos::test::Context &context) {
  using LargeIngress = uos::DebugInputIngress<4, 1, kLargeStreamProfile>;
  using LargeAdmission = uos::DebugIngressAdmission<kLargeStreamProfile>;
  using LargeDrain = uos::DebugAuthorizedDrain<4, kLargeStreamProfile>;
  using LargeUpdate = uos::DebugLifecycleUpdate<kLargeStreamProfile>;

  LargeIngress ingress;
  auto config = uos::test::valid_config(84);
  config.expiry_time_ns = 200;
  UOS_CHECK(context, ingress.open(config, 100) == uos::DebugPolicyError::None);

  LargeUpdate update{};
  update.error = uos::DebugPolicyError::Expired;
  update.active = false;
  update.reset.reason = uos::DebugRevocationReason::Explicit;
  update.reset.active_streams[0] = {88};
  update.reset.active_streams.back() = {9'999};
  update.reset.active_stream_count = 1;
  ingress.tick_into(101, update);
  UOS_CHECK(context, update.error == uos::DebugPolicyError::None);
  UOS_CHECK(context, update.active);
  UOS_CHECK(context, !update.reset.required());
  UOS_CHECK(context, update.reset.active_streams[0] == uos::StreamId{});
  UOS_CHECK(context, update.reset.active_streams.back() == uos::StreamId{9'999});

  LargeAdmission admission{};
  ingress.submit_into(uos::test::debug_touch(11, uos::Lifecycle::Began), 102, admission);
  UOS_CHECK(context, admission.ok());
  LargeDrain drain{};
  ingress.drain_into(102, drain);
  UOS_CHECK(context, drain.queue.count == 1);

  ingress.tick_into(200, update);
  UOS_CHECK(context, update.error == uos::DebugPolicyError::Expired);
  UOS_CHECK(context, !update.active);
  UOS_CHECK(context, update.reset.reason == uos::DebugRevocationReason::Expired);
  UOS_CHECK(context, update.reset.active_stream_count == 1);
  UOS_CHECK(context, update.reset.active_streams[0] == uos::StreamId{1});
  UOS_CHECK(context, ingress.acknowledge_reset(84) == uos::DebugPolicyError::None);

  ingress.tick_into(201, update);
  UOS_CHECK(context, update.error == uos::DebugPolicyError::Revoked);
  UOS_CHECK(context, !update.active);
  UOS_CHECK(context, !update.reset.required());
  UOS_CHECK(context, update.reset.active_stream_count == 0);
  UOS_CHECK(context, update.reset.active_streams[0] == uos::StreamId{});
  UOS_CHECK(context, update.reset.active_streams.back() == uos::StreamId{9'999});
}

} // namespace

int main() {
  uos::test::Context context;
  test_debug_drain_clears_reused_metadata(context);
  test_sparse_drain_touches_only_active_stream_prefixes(context);
  test_large_debug_drain_reuse_clears_only_prior_reset_prefix(context);
  test_large_submit_reuses_storage_and_clears_error_state(context);
  test_large_tick_reuses_storage_and_clears_reset_prefix(context);
  return context.result();
}
