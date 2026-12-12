#pragma once

#include "input_hosted/bounded_queue.hpp"
#include "input_hosted/debug_session_state.hpp"

#include <cstddef>
#include <cstdint>

namespace nebula::experimental::input_hosted {

namespace detail {

// Narrow passkey between the generic queue and the one authorized debug
// ingress. The shared queue names only this core-facing seam; it never names or
// imports DebugInputIngress. All operations remain inaccessible to callers.
class QueueAuthorityAccess final {
  template <std::size_t Capacity, std::size_t MaxProducers, std::size_t MaxStreams>
  friend class ::nebula::experimental::input_hosted::DebugInputIngress;

  template <std::size_t Capacity, std::size_t MaxProducers, std::size_t MaxStreams>
  [[nodiscard]] static BoundedInputQueue<Capacity, MaxProducers, MaxStreams>
  make_debug_queue() noexcept {
    return BoundedInputQueue<Capacity, MaxProducers, MaxStreams>(IngressAuthority::DebugInjection);
  }

  template <std::size_t Capacity, std::size_t MaxProducers, std::size_t MaxStreams>
  [[nodiscard]] static std::size_t
  projected_depth(const BoundedInputQueue<Capacity, MaxProducers, MaxStreams> &queue,
                  const InputEvent &event) noexcept {
    return queue.projected_depth(event);
  }

  template <std::size_t Capacity, std::size_t MaxProducers, std::size_t MaxStreams>
  [[nodiscard]] static std::size_t
  reset_for_discontinuity(BoundedInputQueue<Capacity, MaxProducers, MaxStreams> &queue) noexcept {
    return queue.reset_for_discontinuity();
  }
};

} // namespace detail

template <std::size_t MaxStreams> struct DebugIngressAdmission {
  DebugPolicyError policy_error{DebugPolicyError::None};
  EventShapeError shape_error{EventShapeError::None};
  QueueAdmission queue_admission{};
  std::uint64_t session_id{0};
  DebugSessionReset<MaxStreams> reset{};

  [[nodiscard]] bool ok() const noexcept {
    return policy_error == DebugPolicyError::None && shape_error == EventShapeError::None &&
           queue_admission.error == QueueError::None;
  }
};

template <std::size_t Capacity, std::size_t MaxStreams> struct DebugAuthorizedDrain {
  DebugPolicyError policy_error{DebugPolicyError::None};
  std::uint64_t session_id{0};
  ProducerId producer{};
  DeviceId device{};
  SurfaceId surface{};
  std::uint64_t user_generation{0};
  std::uint64_t surface_generation{0};
  QueueDrain<Capacity, MaxStreams> queue{};
  DebugSessionReset<MaxStreams> reset{};
};

template <std::size_t MaxStreams> struct DebugLifecycleUpdate {
  DebugPolicyError error{DebugPolicyError::None};
  bool active{false};
  DebugSessionReset<MaxStreams> reset{};
};

template <std::size_t Capacity, std::size_t MaxProducers, std::size_t MaxStreams>
class DebugInputIngress {
  static_assert(Capacity >= 2);
  static_assert(Capacity <= kMaxDebugQueueDepth);
  static_assert(MaxProducers > 0);
  static_assert(MaxStreams > 0);

public:
  DebugInputIngress() noexcept
      : queue_(
          detail::QueueAuthorityAccess::make_debug_queue<Capacity, MaxProducers, MaxStreams>()) {}
  DebugInputIngress(const DebugInputIngress &) = delete;
  DebugInputIngress &operator=(const DebugInputIngress &) = delete;
  DebugInputIngress(DebugInputIngress &&) = delete;
  DebugInputIngress &operator=(DebugInputIngress &&) = delete;

  [[nodiscard]] DebugPolicyError open(DebugSessionConfig config,
                                      std::uint64_t trusted_now_ns) noexcept {
    if (pending_reset_session_id_ != 0) {
      return DebugPolicyError::ResetPending;
    }
    if (surface_secure_) {
      return DebugPolicyError::SecureSurfaceDenied;
    }
    if (config.queue_depth_limit > Capacity) {
      return DebugPolicyError::InvalidConfig;
    }
    return policy_.open(config, trusted_now_ns);
  }

  [[nodiscard]] DebugPolicyError acknowledge_reset(std::uint64_t session_id) noexcept {
    if (pending_reset_session_id_ == 0 || session_id != pending_reset_session_id_) {
      return DebugPolicyError::ResetAcknowledgementMismatch;
    }
    pending_reset_session_id_ = 0;
    return DebugPolicyError::None;
  }

  // Hot-path form: the caller owns and can reuse the bounded result storage.
  // Only reset prefixes selected by their count fields are observable.
  void submit_into(InputEvent decoded_event, std::uint64_t trusted_now_ns,
                   DebugIngressAdmission<MaxStreams> &result) noexcept {
    result.policy_error = DebugPolicyError::None;
    result.shape_error = EventShapeError::None;
    result.queue_admission = {};
    result.session_id = policy_.config_.session_id;
    detail::clear_reused_reset(result.reset);
    if (!policy_.active_) {
      result.policy_error =
        policy_.ever_revoked_ ? DebugPolicyError::Revoked : DebugPolicyError::Inactive;
      return;
    }

    decoded_event.producer = policy_.config_.injected_producer;
    decoded_event.device = policy_.config_.bound_device;
    decoded_event.capture_time_ns = trusted_now_ns;
    decoded_event.source = InputSource::SyntheticDebug;
    result.shape_error = validate_event_shape(decoded_event, IngressAuthority::DebugInjection);
    if (result.shape_error != EventShapeError::None) {
      result.policy_error = DebugPolicyError::InvalidEvent;
      return;
    }

    const bool was_active = policy_.active_;
    const DebugAuthorizationContext authorization_context{
      decoded_event.producer_sequence,
      decoded_event.surface,
      trusted_now_ns,
      canonical_payload_size(decoded_event),
      detail::QueueAuthorityAccess::projected_depth(queue_, decoded_event),
      decoded_event.kind,
      surface_secure_};
    const DebugAuthorization authorization = policy_.check_authorization(authorization_context);
    result.policy_error = authorization.error;
    result.session_id = authorization.session_id;
    if (!authorization.ok()) {
      if (was_active && !policy_.active_ &&
          policy_.revocation_reason_ == DebugRevocationReason::Expired) {
        reset_after_policy_revocation_into(DebugRevocationReason::Expired, 0, result.reset);
      }
      return;
    }

    result.policy_error = accepted_state_.validate(decoded_event);
    if (result.policy_error != DebugPolicyError::None) {
      return;
    }
    const std::size_t queued_before_admission = queue_.size();
    result.queue_admission = queue_.admit(decoded_event, trusted_now_ns);
    if (result.queue_admission.error == QueueError::Overflow) {
      // Correct projection returns QueueLimit before this point. Keep this as a
      // fail-closed guard if queue admission and its projection ever diverge.
      policy_.revoke_as(DebugRevocationReason::QueueOverflow);
      reset_after_policy_revocation_into(DebugRevocationReason::QueueOverflow,
                                         queued_before_admission, result.reset);
      return;
    }
    if (result.queue_admission.error == QueueError::None) {
      policy_.commit_authorization(authorization_context);
      accepted_state_.commit(decoded_event);
    }
  }

  // Compatibility form for control paths and existing callers. Event loops
  // should retain one result and call submit_into() to avoid repeatedly
  // initializing storage proportional to MaxStreams.
  [[nodiscard]] DebugIngressAdmission<MaxStreams> submit(InputEvent decoded_event,
                                                         std::uint64_t trusted_now_ns) noexcept {
    DebugIngressAdmission<MaxStreams> result{};
    submit_into(decoded_event, trusted_now_ns, result);
    return result;
  }

  // Reuses caller-owned storage on the event-loop hot path. Array elements
  // beyond the returned count fields are intentionally unspecified.
  void drain_into(std::uint64_t trusted_now_ns,
                  DebugAuthorizedDrain<Capacity, MaxStreams> &result) noexcept {
    result.policy_error = DebugPolicyError::None;
    result.session_id = policy_.config_.session_id;
    result.producer = policy_.config_.injected_producer;
    result.device = policy_.config_.bound_device;
    result.surface = policy_.config_.allowed_surface;
    result.user_generation = policy_.config_.user_generation;
    result.surface_generation = policy_.config_.surface_generation;
    result.queue.count = 0;
    result.queue.discontinuity = false;
    result.queue.cancelled_stream_count = 0;
    detail::clear_reused_reset(result.reset);
    const bool was_active = policy_.active_;
    result.policy_error = policy_.expire_if_needed(trusted_now_ns);
    if (result.policy_error == DebugPolicyError::None) {
      queue_.drain_into(result.queue);
      for (std::size_t index = 0; index < result.queue.count; ++index) {
        delivered_state_.commit(result.queue.events[index].event);
      }
    } else if (was_active && !policy_.active_ &&
               policy_.revocation_reason_ == DebugRevocationReason::Expired) {
      reset_after_policy_revocation_into(DebugRevocationReason::Expired, 0, result.reset);
    }
  }

  [[nodiscard]] DebugAuthorizedDrain<Capacity, MaxStreams>
  drain(std::uint64_t trusted_now_ns) noexcept {
    DebugAuthorizedDrain<Capacity, MaxStreams> result{};
    drain_into(trusted_now_ns, result);
    return result;
  }

  // Caller-owned lifecycle result; stale reset metadata is cleared before
  // every return, touching only the previously active prefixes.
  void tick_into(std::uint64_t trusted_now_ns, DebugLifecycleUpdate<MaxStreams> &result) noexcept {
    result.error = DebugPolicyError::None;
    result.active = false;
    detail::clear_reused_reset(result.reset);
    const bool was_active = policy_.active_;
    result.error = policy_.expire_if_needed(trusted_now_ns);
    if (was_active && !policy_.active_ &&
        policy_.revocation_reason_ == DebugRevocationReason::Expired) {
      reset_after_policy_revocation_into(DebugRevocationReason::Expired, 0, result.reset);
    }
    result.active = policy_.active_;
  }

  [[nodiscard]] DebugLifecycleUpdate<MaxStreams> tick(std::uint64_t trusted_now_ns) noexcept {
    DebugLifecycleUpdate<MaxStreams> result{};
    tick_into(trusted_now_ns, result);
    return result;
  }

  [[nodiscard]] DebugSessionReset<MaxStreams> revoke() noexcept {
    return end_session(DebugRevocationReason::Explicit);
  }
  [[nodiscard]] DebugSessionReset<MaxStreams> on_device_locked() noexcept {
    return end_session(DebugRevocationReason::DeviceLocked);
  }
  [[nodiscard]] DebugSessionReset<MaxStreams> on_development_mode_disabled() noexcept {
    return end_session(DebugRevocationReason::DevelopmentModeDisabled);
  }
  [[nodiscard]] DebugSessionReset<MaxStreams> on_consent_withdrawn() noexcept {
    return end_session(DebugRevocationReason::ConsentWithdrawn);
  }
  [[nodiscard]] DebugSessionReset<MaxStreams> on_transport_closed() noexcept {
    return end_session(DebugRevocationReason::TransportClosed);
  }
  [[nodiscard]] DebugSessionReset<MaxStreams> on_user_switched() noexcept {
    return end_session(DebugRevocationReason::UserSwitched);
  }
  [[nodiscard]] DebugSessionReset<MaxStreams> on_surface_destroyed(SurfaceId surface) noexcept {
    return policy_.active_ && surface == policy_.config_.allowed_surface
             ? end_session(DebugRevocationReason::SurfaceDestroyed)
             : DebugSessionReset<MaxStreams>{};
  }
  [[nodiscard]] DebugSessionReset<MaxStreams> set_surface_secure(bool secure) noexcept {
    if (surface_secure_ == secure) {
      return {};
    }
    surface_secure_ = secure;
    return secure ? end_session(DebugRevocationReason::SurfaceSecured)
                  : DebugSessionReset<MaxStreams>{};
  }

  [[nodiscard]] const QueueCounters &queue_counters() const noexcept { return queue_.counters(); }

private:
  [[nodiscard]] static std::size_t canonical_payload_size(const InputEvent &event) noexcept {
    switch (event.kind) {
    case EventKind::Key:
      return 7;
    case EventKind::Text:
      return 9 + std::get<TextPayload>(event.payload).size;
    case EventKind::Touch:
      return 10;
    case EventKind::Command:
      return 4;
    case EventKind::Focus:
      return 16;
    }
    return kMaxDebugPayloadBytes + 1;
  }

  [[nodiscard]] DebugSessionReset<MaxStreams> end_session(DebugRevocationReason reason) noexcept {
    if (!policy_.active_) {
      return {};
    }
    policy_.revoke_as(reason);
    return reset_after_policy_revocation(reason);
  }

  [[nodiscard]] DebugSessionReset<MaxStreams>
  reset_after_policy_revocation(DebugRevocationReason reason,
                                std::size_t already_discarded = 0) noexcept {
    DebugSessionReset<MaxStreams> reset{};
    reset_after_policy_revocation_into(reason, already_discarded, reset);
    return reset;
  }

  void reset_after_policy_revocation_into(DebugRevocationReason reason,
                                          std::size_t already_discarded,
                                          DebugSessionReset<MaxStreams> &reset) noexcept {
    const std::size_t discarded = detail::QueueAuthorityAccess::reset_for_discontinuity(queue_);
    accepted_state_.clear();
    delivered_state_.take_reset_into(policy_.config_, reason, discarded + already_discarded, reset);
    pending_reset_session_id_ = reset.session_id;
  }

  DebugSessionPolicy policy_{};
  BoundedInputQueue<Capacity, MaxProducers, MaxStreams> queue_;
  detail::DebugActiveState<MaxStreams> accepted_state_{};
  detail::DebugActiveState<MaxStreams> delivered_state_{};
  std::uint64_t pending_reset_session_id_{0};
  bool surface_secure_{false};
};

} // namespace nebula::experimental::input_hosted
