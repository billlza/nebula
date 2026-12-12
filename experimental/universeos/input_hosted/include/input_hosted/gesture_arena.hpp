#pragma once

#include "input_hosted/mobile.hpp"

#include <array>
#include <cstddef>
#include <cstdint>

namespace nebula::experimental::input_hosted {

struct GestureRecognizerId {
  std::uint32_t value{0};
  friend constexpr bool operator==(GestureRecognizerId, GestureRecognizerId) = default;
};

enum class GestureKind : std::uint8_t {
  Tap,
  Pan,
  Pinch,
  LongPress,
  SystemEdge,
};

struct GestureRecognizer {
  GestureRecognizerId id{};
  GestureKind kind{GestureKind::Tap};
  std::int16_t priority{0};
  bool system_owned{false};
};

struct GestureClaim {
  GestureRecognizerId recognizer{};
  std::array<ContactId, 4> contacts{};
  std::size_t contact_count{0};
};

struct GestureSequence {
  std::array<ContactId, 4> contacts{};
  std::size_t contact_count{0};
};

enum class GestureArenaError : std::uint8_t {
  None,
  Frozen,
  InvalidRecognizer,
  DuplicateRecognizer,
  RecognizerLimit,
  NotFrozen,
  ClaimLimit,
  InvalidClaim,
  DuplicateClaim,
};

struct GestureResolution {
  GestureArenaError error{GestureArenaError::None};
  GestureRecognizerId winner{};
  std::size_t rejected_claims{0};
};

class GestureArena {
public:
  static constexpr std::size_t kMaxRecognizers = 8;
  static constexpr std::size_t kMaxClaims = 8;

  [[nodiscard]] GestureArenaError register_recognizer(GestureRecognizer recognizer) noexcept;
  void freeze() noexcept { frozen_ = true; }
  [[nodiscard]] GestureResolution resolve(const GestureSequence &sequence,
                                          const std::array<GestureClaim, kMaxClaims> &claims,
                                          std::size_t claim_count) const noexcept;

private:
  [[nodiscard]] const GestureRecognizer *find(GestureRecognizerId id) const noexcept;

  std::array<GestureRecognizer, kMaxRecognizers> recognizers_{};
  std::size_t recognizer_count_{0};
  bool frozen_{false};
};

} // namespace nebula::experimental::input_hosted
