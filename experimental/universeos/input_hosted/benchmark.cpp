#include "input_hosted/bounded_queue.hpp"
#include "input_hosted/debug_ingress.hpp"

#include <chrono>
#include <cstdint>
#include <iostream>
#include <limits>
#include <variant>

namespace uos = nebula::experimental::input_hosted;

namespace {

struct BenchmarkResult {
  std::uint64_t operations{0};
  std::int64_t elapsed_ns{0};
};

BenchmarkResult benchmark_key_queue() {
  constexpr std::uint64_t kOperations = 100'000;
  uos::BoundedInputQueue<64, 1, 1> queue;
  uos::InputEvent event{};
  event.producer = {1};
  event.device = {1};
  event.surface = {1};
  event.kind = uos::EventKind::Key;
  event.payload = uos::KeyPayload{4, 0, uos::CoreKeyTransition::Down, false};
  uos::QueueDrain<64, 1> drain_buffer{};

  const auto start = std::chrono::steady_clock::now();
  for (std::uint64_t index = 1; index <= kOperations; ++index) {
    if (queue.size() == 64) {
      queue.drain_into(drain_buffer);
    }
    event.producer_sequence = index;
    event.trace = {index};
    event.capture_time_ns = index;
    if (queue.admit(event, index).error != uos::QueueError::None) {
      return {};
    }
  }
  const auto elapsed =
    std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - start)
      .count();
  const auto counters = queue.counters();
  return counters.enqueued == kOperations && counters.overflows == 0
           ? BenchmarkResult{kOperations, elapsed}
           : BenchmarkResult{};
}

BenchmarkResult benchmark_prediction_cleanup() {
  constexpr std::uint64_t kRounds = 1'000;
  constexpr std::uint64_t kPredictionsPerRound = 64;
  uos::BoundedInputQueue<64, 1, 1> queue;
  uos::InputEvent event{};
  event.producer = {1};
  event.device = {1};
  event.surface = {1};
  event.stream = {1};
  event.trace = {1};
  event.kind = uos::EventKind::Touch;
  event.lifecycle = uos::Lifecycle::Began;
  event.payload = uos::TouchPayload{0, 0, 0};
  event.producer_sequence = 1;
  event.capture_time_ns = 1;
  if (queue.admit(event, 1).error != uos::QueueError::None) {
    return {};
  }
  uos::QueueDrain<64, 1> drain_buffer{};
  queue.drain_into(drain_buffer);

  std::uint64_t sequence = 1;
  std::uint64_t actual_time = 1;
  constexpr std::uint64_t kAcceptanceTime = std::numeric_limits<std::uint64_t>::max();
  const auto start = std::chrono::steady_clock::now();
  for (std::uint64_t round = 0; round < kRounds; ++round) {
    for (std::uint64_t prediction = 0; prediction < kPredictionsPerRound; ++prediction) {
      event.producer_sequence = ++sequence;
      event.trace = {sequence};
      event.capture_time_ns = actual_time + 100 + prediction;
      event.lifecycle = uos::Lifecycle::Moved;
      event.sample_kind = uos::SampleKind::Predicted;
      if (queue.admit(event, kAcceptanceTime).error != uos::QueueError::None) {
        return {};
      }
    }
    event.producer_sequence = ++sequence;
    event.trace = {sequence};
    event.capture_time_ns = ++actual_time;
    event.sample_kind = uos::SampleKind::Actual;
    if (queue.admit(event, kAcceptanceTime).error != uos::QueueError::None) {
      return {};
    }
    queue.drain_into(drain_buffer);
    if (drain_buffer.count != 1 ||
        drain_buffer.events[0].event.sample_kind != uos::SampleKind::Actual) {
      return {};
    }
  }
  const auto elapsed =
    std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - start)
      .count();
  const std::uint64_t operations = kRounds * (kPredictionsPerRound + 1);
  return queue.counters().dropped_predictions == kRounds * kPredictionsPerRound
           ? BenchmarkResult{operations, elapsed}
           : BenchmarkResult{};
}

BenchmarkResult benchmark_debug_reset() {
  uos::DebugInputIngress<64, 1, 1> ingress;
  uos::DebugSessionConfig config{};
  config.session_id = 1;
  config.allowed_surface = {1};
  config.issued_time_ns = 1;
  config.expiry_time_ns = 1'000'000'000;
  config.sequence_floor = 0;
  config.events_per_second = 10'000;
  config.burst = 64;
  config.payload_limit_bytes = 7;
  config.queue_depth_limit = 64;
  config.development_mode = true;
  config.on_device_consent = true;
  config.external_claims = {true, true, true};
  config.event_capabilities.key = true;
  config.injected_producer = {1};
  config.bound_device = {1};
  config.user_generation = 1;
  config.surface_generation = 1;
  if (ingress.open(config, 1) != uos::DebugPolicyError::None) {
    return {};
  }

  uos::InputEvent event{};
  event.surface = {1};
  event.kind = uos::EventKind::Key;
  for (std::uint64_t index = 1; index <= uos::kMaxDebugActiveKeys; ++index) {
    event.producer_sequence = index;
    event.trace = {index};
    event.payload =
      uos::KeyPayload{static_cast<std::uint32_t>(index), 0, uos::CoreKeyTransition::Down, false};
    if (!ingress.submit(event, index).ok()) {
      return {};
    }
  }
  uos::DebugAuthorizedDrain<64, 1> drain_buffer{};
  ingress.drain_into(uos::kMaxDebugActiveKeys, drain_buffer);
  if (drain_buffer.queue.count != uos::kMaxDebugActiveKeys) {
    return {};
  }
  // Setup and delivery are intentionally outside the timed region. This
  // measurement is the bounded reset-state walk only.
  const auto start = std::chrono::steady_clock::now();
  const auto reset = ingress.on_transport_closed();
  const auto elapsed =
    std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - start)
      .count();
  return reset.pressed_key_count == uos::kMaxDebugActiveKeys
           ? BenchmarkResult{uos::kMaxDebugActiveKeys, elapsed}
           : BenchmarkResult{};
}

BenchmarkResult benchmark_debug_reused_results() {
  constexpr std::size_t kLargeStreamProfile = 4'096;
  constexpr std::size_t kQueueCapacity = 64;
  constexpr std::uint64_t kSubmissions = 100'000;
  constexpr std::uint64_t kTokenIntervalNs = uos::kDebugTokenScale / uos::kMaxDebugRatePerSecond;
  using LargeIngress = uos::DebugInputIngress<kQueueCapacity, 1, kLargeStreamProfile>;

  LargeIngress ingress;
  uos::DebugSessionConfig config{};
  config.session_id = 2;
  config.allowed_surface = {1};
  config.issued_time_ns = 1;
  config.expiry_time_ns = 1 + uos::kMaxDebugSessionLifetimeNs;
  config.sequence_floor = 0;
  config.events_per_second = uos::kMaxDebugRatePerSecond;
  config.burst = static_cast<std::uint32_t>(kQueueCapacity);
  config.payload_limit_bytes = 7;
  config.queue_depth_limit = kQueueCapacity;
  config.development_mode = true;
  config.on_device_consent = true;
  config.external_claims = {true, true, true};
  config.event_capabilities.key = true;
  config.injected_producer = {1};
  config.bound_device = {1};
  config.user_generation = 1;
  config.surface_generation = 1;
  if (ingress.open(config, 1) != uos::DebugPolicyError::None) {
    return {};
  }

  uos::InputEvent event{};
  event.surface = {1};
  event.kind = uos::EventKind::Key;
  event.payload = uos::KeyPayload{4, 0, uos::CoreKeyTransition::Down, false};
  uos::DebugIngressAdmission<kLargeStreamProfile> admission{};
  uos::DebugLifecycleUpdate<kLargeStreamProfile> lifecycle{};
  uos::DebugAuthorizedDrain<kQueueCapacity, kLargeStreamProfile> drain{};
  std::size_t queued = 0;

  const auto start = std::chrono::steady_clock::now();
  for (std::uint64_t index = 1; index <= kSubmissions; ++index) {
    const std::uint64_t now_ns = 1 + index * kTokenIntervalNs;
    event.producer_sequence = index;
    event.trace = {index};
    std::get<uos::KeyPayload>(event.payload).transition =
      (index & 1U) != 0 ? uos::CoreKeyTransition::Down : uos::CoreKeyTransition::Up;
    ingress.submit_into(event, now_ns, admission);
    if (!admission.ok()) {
      return {};
    }
    ingress.tick_into(now_ns, lifecycle);
    if (lifecycle.error != uos::DebugPolicyError::None || !lifecycle.active) {
      return {};
    }
    ++queued;
    if (queued == kQueueCapacity) {
      ingress.drain_into(now_ns, drain);
      if (drain.queue.count != kQueueCapacity) {
        return {};
      }
      queued = 0;
    }
  }
  if (queued != 0) {
    ingress.drain_into(1 + kSubmissions * kTokenIntervalNs, drain);
    if (drain.queue.count != queued) {
      return {};
    }
  }
  const auto elapsed =
    std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - start)
      .count();
  return ingress.queue_counters().enqueued == kSubmissions
           ? BenchmarkResult{kSubmissions * 2, elapsed}
           : BenchmarkResult{};
}

} // namespace

int main() {
  const BenchmarkResult key_queue = benchmark_key_queue();
  const BenchmarkResult prediction_cleanup = benchmark_prediction_cleanup();
  const BenchmarkResult debug_reset = benchmark_debug_reset();
  const BenchmarkResult debug_reused_results = benchmark_debug_reused_results();
  if (key_queue.operations == 0 || prediction_cleanup.operations == 0 ||
      debug_reset.operations == 0 || debug_reused_results.operations == 0) {
    std::cerr << "hosted benchmark invariant failed\n";
    return 1;
  }
  std::cout << "evidence_scope=hosted_algorithm_only physical_latency_evidence=0"
            << " key_operations=" << key_queue.operations
            << " key_elapsed_ns=" << key_queue.elapsed_ns
            << " prediction_operations=" << prediction_cleanup.operations
            << " prediction_elapsed_ns=" << prediction_cleanup.elapsed_ns
            << " reset_keys=" << debug_reset.operations
            << " debug_reset_elapsed_ns=" << debug_reset.elapsed_ns
            << " debug_reused_result_operations=" << debug_reused_results.operations
            << " debug_reused_result_elapsed_ns=" << debug_reused_results.elapsed_ns << '\n';
  return 0;
}
