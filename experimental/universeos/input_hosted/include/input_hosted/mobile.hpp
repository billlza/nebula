#pragma once

#include "input_hosted/core_event.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>

namespace nebula::experimental::input_hosted {

struct ContactId {
  std::uint64_t value{0};
  friend constexpr bool operator==(ContactId, ContactId) = default;
};

enum class TouchPhase : std::uint8_t {
  Began,
  Moved,
  Ended,
  Cancelled,
};

enum class TouchSampleKind : std::uint8_t {
  Actual,
  Coalesced,
  Predicted,
};

struct TouchSample {
  ContactId contact{};
  TouchPhase phase{TouchPhase::Began};
  TouchSampleKind kind{TouchSampleKind::Actual};
  std::uint64_t capture_time_ns{0};
  std::int32_t x_subpixels{0};
  std::int32_t y_subpixels{0};
};

inline constexpr std::size_t kMaxActualSamplesPerFrame = 12;
inline constexpr std::size_t kMaxCoalescedSamplesPerFrame = 32;
inline constexpr std::size_t kMaxPredictedSamplesPerFrame = 16;
inline constexpr std::size_t kMaxPredictionsPerContact = 4;

struct TouchFrame {
  std::array<TouchSample, kMaxActualSamplesPerFrame> actual{};
  std::array<TouchSample, kMaxCoalescedSamplesPerFrame> coalesced{};
  std::array<TouchSample, kMaxPredictedSamplesPerFrame> predicted{};
  std::size_t actual_count{0};
  std::size_t coalesced_count{0};
  std::size_t predicted_count{0};
};

enum class TouchError : std::uint8_t {
  None,
  FrameLimit,
  MissingIdentity,
  InvalidKind,
  InvalidEnum,
  DuplicateActual,
  ContactLimit,
  LifecycleViolation,
  TimestampRegression,
  HistoricalSampleOutOfRange,
  PredictionOutOfRange,
  PredictionLimit,
};

struct TouchFrameResult {
  TouchError error{TouchError::None};
  std::size_t invalidated_predictions{0};
  std::size_t active_contacts{0};
};

struct TouchCancellationResult {
  TouchError error{TouchError::None};
  std::array<TouchSample, kMaxActualSamplesPerFrame> samples{};
  std::size_t count{0};
};

class MobileTouchModel {
public:
  static constexpr std::size_t kMaxContacts = kMaxActualSamplesPerFrame;

  // Single-owner mutable state; callers must serialize frames and
  // interruptions before invoking this API. No method is thread-safe.

  [[nodiscard]] TouchFrameResult apply(const TouchFrame &frame) noexcept;
  [[nodiscard]] TouchCancellationResult cancel_all(std::uint64_t capture_time_ns) noexcept;
  [[nodiscard]] std::size_t active_contacts() const noexcept;
  [[nodiscard]] std::size_t prediction_count(ContactId contact) const noexcept;

private:
  struct ContactState {
    ContactId id{};
    std::uint64_t last_actual_time_ns{0};
    std::array<std::uint64_t, kMaxPredictionsPerContact> prediction_times{};
    std::size_t prediction_count{0};
    bool used{false};
    bool active{false};
  };

  [[nodiscard]] static std::size_t
  find_contact(const std::array<ContactState, kMaxContacts> &states, ContactId id) noexcept;
  [[nodiscard]] static std::size_t
  find_or_free(const std::array<ContactState, kMaxContacts> &states, ContactId id) noexcept;
  [[nodiscard]] static std::size_t
  count_active(const std::array<ContactState, kMaxContacts> &states) noexcept;

  std::array<ContactState, kMaxContacts> contacts_{};
};

struct TouchEventContext {
  ProducerId producer{};
  std::uint64_t producer_sequence{0};
  DeviceId device{};
  SurfaceId surface{};
  TraceId trace{};
  InputSource source{InputSource::Physical};
};

[[nodiscard]] std::optional<InputEvent> make_input_event(const TouchSample &sample,
                                                         TouchEventContext context) noexcept;

} // namespace nebula::experimental::input_hosted
