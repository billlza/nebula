#include "input_hosted/debug_policy.hpp"

#include <limits>

namespace nebula::experimental::input_hosted {
namespace {

[[nodiscard]] bool allows_event_kind(const DebugEventCapabilities &capabilities,
                                     EventKind kind) noexcept {
  switch (kind) {
  case EventKind::Key:
    return capabilities.key;
  case EventKind::Touch:
    return capabilities.touch;
  case EventKind::Text:
    return capabilities.text;
  case EventKind::Command:
  case EventKind::Focus:
    return false;
  }
  return false;
}

[[nodiscard]] DebugPolicyError validate_config(const DebugSessionConfig &config,
                                               std::uint64_t now_ns) noexcept {
  if (config.session_id == 0 ||
      config.sequence_floor == std::numeric_limits<std::uint64_t>::max() ||
      config.allowed_surface.value == 0 || config.issued_time_ns == 0 ||
      config.issued_time_ns > now_ns || config.expiry_time_ns <= now_ns ||
      config.expiry_time_ns - config.issued_time_ns > kMaxDebugSessionLifetimeNs ||
      config.events_per_second == 0 || config.events_per_second > kMaxDebugRatePerSecond ||
      config.burst == 0 || config.burst > kMaxDebugBurst || config.payload_limit_bytes == 0 ||
      config.payload_limit_bytes > kMaxDebugPayloadBytes || config.queue_depth_limit == 0 ||
      config.queue_depth_limit > kMaxDebugQueueDepth || config.injected_producer.value == 0 ||
      config.bound_device.value == 0 || config.user_generation == 0 ||
      config.surface_generation == 0 ||
      (!config.event_capabilities.key && !config.event_capabilities.touch &&
       !config.event_capabilities.text)) {
    return DebugPolicyError::InvalidConfig;
  }
  if (!config.development_mode) {
    return DebugPolicyError::DevelopmentModeRequired;
  }
  if (!config.on_device_consent) {
    return DebugPolicyError::ConsentRequired;
  }
  if (!config.external_claims.transport_authenticated) {
    return DebugPolicyError::AuthenticationRequired;
  }
  if (!config.external_claims.device_bound) {
    return DebugPolicyError::DeviceBindingRequired;
  }
  if (!config.external_claims.input_inject_capability) {
    return DebugPolicyError::CapabilityRequired;
  }
  return DebugPolicyError::None;
}

} // namespace

DebugPolicyError DebugSessionPolicy::open(DebugSessionConfig config,
                                          std::uint64_t now_ns) noexcept {
  if (active_) {
    return DebugPolicyError::AlreadyActive;
  }
  for (std::size_t index = 0; index < session_history_count_; ++index) {
    if (session_history_[index] == config.session_id) {
      return DebugPolicyError::SessionIdReuse;
    }
  }
  if (session_history_count_ == session_history_.size()) {
    return DebugPolicyError::SessionHistoryLimit;
  }
  const DebugPolicyError error = validate_config(config, now_ns);
  if (error != DebugPolicyError::None) {
    return error;
  }
  config_ = config;
  session_history_[session_history_count_++] = config.session_id;
  last_sequence_ = config.sequence_floor;
  last_time_ns_ = now_ns;
  scaled_tokens_ = static_cast<std::uint64_t>(config.burst) * kDebugTokenScale;
  active_ = true;
  ever_revoked_ = false;
  revocation_reason_ = DebugRevocationReason::None;
  return DebugPolicyError::None;
}

DebugAuthorization
DebugSessionPolicy::check_authorization(const DebugAuthorizationContext &request) noexcept {
  const DebugPolicyError lifetime_error = expire_if_needed(request.now_ns);
  if (lifetime_error != DebugPolicyError::None) {
    return {lifetime_error, std::nullopt, config_.session_id};
  }
  if (request.sequence <= last_sequence_) {
    return {DebugPolicyError::Replay, std::nullopt, config_.session_id};
  }
  if (request.surface != config_.allowed_surface) {
    return {DebugPolicyError::SurfaceDenied, std::nullopt, config_.session_id};
  }
  if (request.payload_size_bytes > config_.payload_limit_bytes) {
    return {DebugPolicyError::PayloadLimit, std::nullopt, config_.session_id};
  }
  if (request.resulting_queue_depth > config_.queue_depth_limit) {
    return {DebugPolicyError::QueueLimit, std::nullopt, config_.session_id};
  }
  if (request.secure_surface) {
    return {DebugPolicyError::SecureSurfaceDenied, std::nullopt, config_.session_id};
  }
  if (!allows_event_kind(config_.event_capabilities, request.event_kind)) {
    return {DebugPolicyError::EventKindDenied, std::nullopt, config_.session_id};
  }

  if (refilled_tokens(request.now_ns) < kDebugTokenScale) {
    return {DebugPolicyError::RateLimit, std::nullopt, config_.session_id};
  }
  return {DebugPolicyError::None, InputSource::SyntheticDebug, config_.session_id};
}

void DebugSessionPolicy::commit_authorization(const DebugAuthorizationContext &request) noexcept {
  scaled_tokens_ = refilled_tokens(request.now_ns) - kDebugTokenScale;
  last_sequence_ = request.sequence;
  last_time_ns_ = request.now_ns;
}

DebugPolicyError DebugSessionPolicy::expire_if_needed(std::uint64_t now_ns) noexcept {
  if (!active_) {
    return ever_revoked_ ? DebugPolicyError::Revoked : DebugPolicyError::Inactive;
  }
  if (now_ns < last_time_ns_) {
    return DebugPolicyError::TimestampRegression;
  }
  if (now_ns >= config_.expiry_time_ns) {
    revoke_as(DebugRevocationReason::Expired);
    return DebugPolicyError::Expired;
  }
  return DebugPolicyError::None;
}

void DebugSessionPolicy::revoke_as(DebugRevocationReason reason) noexcept {
  if (!active_) {
    return;
  }
  active_ = false;
  ever_revoked_ = true;
  scaled_tokens_ = 0;
  revocation_reason_ = reason;
}

std::uint64_t DebugSessionPolicy::refilled_tokens(std::uint64_t now_ns) const noexcept {
  const std::uint64_t elapsed = now_ns - last_time_ns_;
  const std::uint64_t capacity = static_cast<std::uint64_t>(config_.burst) * kDebugTokenScale;
  const std::uint64_t rate = config_.events_per_second;
  std::uint64_t added = capacity;
  if (elapsed <= std::numeric_limits<std::uint64_t>::max() / rate) {
    added = elapsed * rate;
  }
  if (added >= capacity - scaled_tokens_) {
    return capacity;
  }
  return scaled_tokens_ + added;
}

} // namespace nebula::experimental::input_hosted
