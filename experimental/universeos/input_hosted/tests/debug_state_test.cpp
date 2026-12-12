#include "debug_test_support.hpp"
#include "input_hosted/debug_ingress.hpp"
#include "test_support.hpp"

#include <cstdint>
#include <limits>

namespace uos = nebula::experimental::input_hosted;

namespace {

using uos::test::debug_composition;
using uos::test::debug_key;
using uos::test::valid_config;

static_assert(uos::kMaxDebugSessionLifetimeNs < std::numeric_limits<std::uint64_t>::max() - 100);
static_assert(uos::kMaxDebugRatePerSecond < std::numeric_limits<std::uint32_t>::max());
static_assert(uos::kMaxDebugBurst < std::numeric_limits<std::uint32_t>::max());
static_assert(uos::kMaxDebugPayloadBytes < std::numeric_limits<std::size_t>::max());
static_assert(uos::kMaxDebugQueueDepth < std::numeric_limits<std::size_t>::max());

void test_key_state_exact_limit(uos::test::Context &context) {
  using KeyIngress = uos::DebugInputIngress<uos::kMaxDebugQueueDepth, 1, 1>;

  auto config = valid_config(70);
  config.events_per_second = uos::kMaxDebugRatePerSecond;
  config.burst = static_cast<std::uint32_t>(uos::kMaxDebugActiveKeys + 2);
  config.queue_depth_limit = uos::kMaxDebugQueueDepth;
  KeyIngress ingress;
  UOS_CHECK(context, ingress.open(config, 100) == uos::DebugPolicyError::None);

  for (std::uint32_t usage = 1; usage <= uos::kMaxDebugActiveKeys; ++usage) {
    const std::uint64_t offset = usage - 1;
    UOS_CHECK(
      context,
      ingress.submit(debug_key(11 + offset, uos::CoreKeyTransition::Down, usage), 101 + offset)
        .ok());
  }

  const std::uint64_t rejected_sequence = 11 + uos::kMaxDebugActiveKeys;
  const std::uint64_t rejected_time = 101 + uos::kMaxDebugActiveKeys;
  UOS_CHECK(context,
            ingress
                .submit(debug_key(rejected_sequence, uos::CoreKeyTransition::Down,
                                  static_cast<std::uint32_t>(uos::kMaxDebugActiveKeys + 1)),
                        rejected_time)
                .policy_error == uos::DebugPolicyError::ActiveStateLimit);
  UOS_CHECK(
    context,
    ingress.submit(debug_key(rejected_sequence, uos::CoreKeyTransition::Up, 1), rejected_time)
      .ok());

  UOS_CHECK(context, ingress.drain(rejected_time).queue.count == uos::kMaxDebugActiveKeys + 1);
  UOS_CHECK(context, ingress.revoke().pressed_key_count == uos::kMaxDebugActiveKeys - 1);
}

void test_composition_state_exact_limit(uos::test::Context &context) {
  using CompositionIngress = uos::DebugInputIngress<64, 1, 1>;

  auto config = valid_config(71);
  config.events_per_second = uos::kMaxDebugRatePerSecond;
  config.burst = static_cast<std::uint32_t>(uos::kMaxDebugActiveCompositions + 2);
  config.queue_depth_limit = 64;
  config.event_capabilities.text = true;
  CompositionIngress ingress;
  UOS_CHECK(context, ingress.open(config, 100) == uos::DebugPolicyError::None);

  for (std::uint64_t composition_id = 1; composition_id <= uos::kMaxDebugActiveCompositions;
       ++composition_id) {
    const std::uint64_t offset = composition_id - 1;
    UOS_CHECK(context, ingress
                         .submit(debug_composition(11 + offset, uos::CoreTextKind::CompositionBegan,
                                                   composition_id),
                                 101 + offset)
                         .ok());
  }

  const std::uint64_t rejected_sequence = 11 + uos::kMaxDebugActiveCompositions;
  const std::uint64_t rejected_time = 101 + uos::kMaxDebugActiveCompositions;
  UOS_CHECK(context,
            ingress
                .submit(debug_composition(rejected_sequence, uos::CoreTextKind::CompositionBegan,
                                          uos::kMaxDebugActiveCompositions + 1),
                        rejected_time)
                .policy_error == uos::DebugPolicyError::ActiveStateLimit);
  UOS_CHECK(context, ingress
                       .submit(debug_composition(rejected_sequence,
                                                 uos::CoreTextKind::CompositionCommitted, 1),
                               rejected_time)
                       .ok());

  UOS_CHECK(context,
            ingress.drain(rejected_time).queue.count == uos::kMaxDebugActiveCompositions + 1);
  UOS_CHECK(context, ingress.revoke().composition_count == uos::kMaxDebugActiveCompositions - 1);
}

void test_config_exact_maxima(uos::test::Context &context) {
  using ConfigIngress = uos::DebugInputIngress<uos::kMaxDebugQueueDepth, 1, 1>;

  auto expect_open = [&](const uos::DebugSessionConfig &config, uos::DebugPolicyError expected) {
    ConfigIngress ingress;
    UOS_CHECK(context, ingress.open(config, 100) == expected);
  };

  auto exact = valid_config(72);
  exact.expiry_time_ns = exact.issued_time_ns + uos::kMaxDebugSessionLifetimeNs;
  exact.events_per_second = uos::kMaxDebugRatePerSecond;
  exact.burst = uos::kMaxDebugBurst;
  exact.payload_limit_bytes = uos::kMaxDebugPayloadBytes;
  exact.queue_depth_limit = uos::kMaxDebugQueueDepth;
  expect_open(exact, uos::DebugPolicyError::None);

  auto above = exact;
  above.expiry_time_ns = exact.expiry_time_ns + 1;
  expect_open(above, uos::DebugPolicyError::InvalidConfig);
  above = exact;
  above.events_per_second = uos::kMaxDebugRatePerSecond + 1;
  expect_open(above, uos::DebugPolicyError::InvalidConfig);
  above = exact;
  above.burst = uos::kMaxDebugBurst + 1;
  expect_open(above, uos::DebugPolicyError::InvalidConfig);
  above = exact;
  above.payload_limit_bytes = uos::kMaxDebugPayloadBytes + 1;
  expect_open(above, uos::DebugPolicyError::InvalidConfig);
  above = exact;
  above.queue_depth_limit = uos::kMaxDebugQueueDepth + 1;
  expect_open(above, uos::DebugPolicyError::InvalidConfig);
}

} // namespace

int main() {
  uos::test::Context context;
  test_key_state_exact_limit(context);
  test_composition_state_exact_limit(context);
  test_config_exact_maxima(context);
  return context.result();
}
