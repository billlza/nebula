#pragma once

#include "input_hosted/core_event.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>

namespace nebula::experimental::input_hosted {

inline constexpr std::uint64_t kDebugTokenScale = 1'000'000'000ULL;
inline constexpr std::uint64_t kMaxDebugSessionLifetimeNs = 60ULL * 60ULL * kDebugTokenScale;
inline constexpr std::uint32_t kMaxDebugRatePerSecond = 10'000;
inline constexpr std::uint32_t kMaxDebugBurst = 1'024;
inline constexpr std::size_t kMaxDebugPayloadBytes = 4'096;
inline constexpr std::size_t kMaxDebugQueueDepth = 256;
inline constexpr std::size_t kMaxDebugSessionHistory = 32;
inline constexpr std::size_t kMaxDebugActiveKeys = 64;

template <std::size_t Capacity, std::size_t MaxProducers, std::size_t MaxStreams>
class DebugInputIngress;

struct ExternalDebugClaims {
  bool transport_authenticated{false};
  bool device_bound{false};
  bool input_inject_capability{false};
};

struct DebugEventCapabilities {
  bool key{false};
  bool touch{false};
  bool text{false};
};

struct DebugSessionConfig {
  std::uint64_t session_id{0};
  SurfaceId allowed_surface{};
  std::uint64_t issued_time_ns{0};
  std::uint64_t expiry_time_ns{0};
  std::uint64_t sequence_floor{0};
  std::uint32_t events_per_second{0};
  std::uint32_t burst{0};
  std::size_t payload_limit_bytes{0};
  std::size_t queue_depth_limit{0};
  bool development_mode{false};
  bool on_device_consent{false};
  ExternalDebugClaims external_claims{};
  DebugEventCapabilities event_capabilities{};
  ProducerId injected_producer{};
  DeviceId bound_device{};
  std::uint64_t user_generation{0};
  std::uint64_t surface_generation{0};
};

struct DebugAuthorizationContext {
  std::uint64_t sequence{0};
  SurfaceId surface{};
  std::uint64_t now_ns{0};
  std::size_t payload_size_bytes{0};
  std::size_t resulting_queue_depth{0};
  EventKind event_kind{EventKind::Key};
  bool secure_surface{false};
};

enum class DebugPolicyError : std::uint8_t {
  None,
  AlreadyActive,
  SessionIdReuse,
  SessionHistoryLimit,
  Inactive,
  InvalidConfig,
  DevelopmentModeRequired,
  ConsentRequired,
  AuthenticationRequired,
  DeviceBindingRequired,
  CapabilityRequired,
  Expired,
  TimestampRegression,
  Replay,
  SurfaceDenied,
  PayloadLimit,
  QueueLimit,
  RateLimit,
  EventKindDenied,
  SecureSurfaceDenied,
  InvalidEvent,
  ActiveStateLimit,
  ResetPending,
  ResetAcknowledgementMismatch,
  Revoked,
};

enum class DebugRevocationReason : std::uint8_t {
  None,
  Explicit,
  DeviceLocked,
  DevelopmentModeDisabled,
  ConsentWithdrawn,
  TransportClosed,
  UserSwitched,
  SurfaceSecured,
  SurfaceDestroyed,
  QueueOverflow,
  Expired,
};

struct DebugAuthorization {
  DebugPolicyError error{DebugPolicyError::None};
  std::optional<InputSource> source{};
  std::uint64_t session_id{0};

  [[nodiscard]] bool ok() const noexcept {
    return error == DebugPolicyError::None && source.has_value();
  }
};

class DebugSessionPolicy {
public:
  DebugSessionPolicy() = default;

private:
  template <std::size_t Capacity, std::size_t MaxProducers, std::size_t MaxStreams>
  friend class DebugInputIngress;

  // Single-owner mutable policy. Transport threads must serialize requests and
  // teardown signals through DebugInputIngress before reaching this model.
  [[nodiscard]] DebugPolicyError open(DebugSessionConfig config, std::uint64_t now_ns) noexcept;
  [[nodiscard]] DebugAuthorization
  check_authorization(const DebugAuthorizationContext &request) noexcept;
  void commit_authorization(const DebugAuthorizationContext &request) noexcept;
  [[nodiscard]] DebugPolicyError expire_if_needed(std::uint64_t now_ns) noexcept;
  void revoke_as(DebugRevocationReason reason) noexcept;
  [[nodiscard]] std::uint64_t refilled_tokens(std::uint64_t now_ns) const noexcept;

  DebugSessionConfig config_{};
  std::uint64_t last_sequence_{0};
  std::uint64_t last_time_ns_{0};
  std::uint64_t scaled_tokens_{0};
  std::array<std::uint64_t, kMaxDebugSessionHistory> session_history_{};
  std::size_t session_history_count_{0};
  bool active_{false};
  bool ever_revoked_{false};
  DebugRevocationReason revocation_reason_{DebugRevocationReason::None};
};

} // namespace nebula::experimental::input_hosted
