#include "input_hosted/gesture_arena.hpp"

namespace nebula::experimental::input_hosted {
namespace {

[[nodiscard]] bool outranks(const GestureRecognizer &candidate,
                            const GestureRecognizer &current) noexcept {
  if (candidate.system_owned != current.system_owned) {
    return candidate.system_owned;
  }
  if (candidate.priority != current.priority) {
    return candidate.priority > current.priority;
  }
  return candidate.id.value < current.id.value;
}

[[nodiscard]] bool valid_contact_set(const GestureSequence &sequence) noexcept {
  if (sequence.contact_count == 0 || sequence.contact_count > sequence.contacts.size()) {
    return false;
  }
  for (std::size_t index = 0; index < sequence.contact_count; ++index) {
    if (sequence.contacts[index].value == 0) {
      return false;
    }
    for (std::size_t prior = 0; prior < index; ++prior) {
      if (sequence.contacts[prior] == sequence.contacts[index]) {
        return false;
      }
    }
  }
  return true;
}

[[nodiscard]] bool same_contact_set(const GestureSequence &sequence,
                                    const GestureClaim &claim) noexcept {
  if (claim.contact_count != sequence.contact_count) {
    return false;
  }
  for (std::size_t index = 0; index < claim.contact_count; ++index) {
    for (std::size_t prior = 0; prior < index; ++prior) {
      if (claim.contacts[prior] == claim.contacts[index]) {
        return false;
      }
    }
    bool found = false;
    for (std::size_t expected = 0; expected < sequence.contact_count; ++expected) {
      found = found || claim.contacts[index] == sequence.contacts[expected];
    }
    if (!found) {
      return false;
    }
  }
  return true;
}

} // namespace

GestureArenaError GestureArena::register_recognizer(GestureRecognizer recognizer) noexcept {
  if (frozen_) {
    return GestureArenaError::Frozen;
  }
  if (recognizer.id.value == 0 ||
      (recognizer.kind != GestureKind::Tap && recognizer.kind != GestureKind::Pan &&
       recognizer.kind != GestureKind::Pinch && recognizer.kind != GestureKind::LongPress &&
       recognizer.kind != GestureKind::SystemEdge) ||
      (recognizer.kind == GestureKind::SystemEdge && !recognizer.system_owned)) {
    return GestureArenaError::InvalidRecognizer;
  }
  if (find(recognizer.id) != nullptr) {
    return GestureArenaError::DuplicateRecognizer;
  }
  if (recognizer_count_ == kMaxRecognizers) {
    return GestureArenaError::RecognizerLimit;
  }
  recognizers_[recognizer_count_++] = recognizer;
  return GestureArenaError::None;
}

GestureResolution GestureArena::resolve(const GestureSequence &sequence,
                                        const std::array<GestureClaim, kMaxClaims> &claims,
                                        std::size_t claim_count) const noexcept {
  if (!frozen_) {
    return {GestureArenaError::NotFrozen, {}, 0};
  }
  if (claim_count > claims.size()) {
    return {GestureArenaError::ClaimLimit, {}, 0};
  }
  if (!valid_contact_set(sequence)) {
    return {GestureArenaError::InvalidClaim, {}, 0};
  }
  const GestureRecognizer *winner = nullptr;
  for (std::size_t index = 0; index < claim_count; ++index) {
    const GestureClaim &claim = claims[index];
    const GestureRecognizer *recognizer = find(claim.recognizer);
    const bool valid_cardinality =
      recognizer != nullptr &&
      ((recognizer->kind == GestureKind::Pinch && sequence.contact_count >= 2) ||
       (recognizer->kind != GestureKind::Pinch && sequence.contact_count == 1));
    if (!valid_cardinality || !same_contact_set(sequence, claim)) {
      return {GestureArenaError::InvalidClaim, {}, 0};
    }
    for (std::size_t prior = 0; prior < index; ++prior) {
      if (claims[prior].recognizer == claim.recognizer) {
        return {GestureArenaError::DuplicateClaim, {}, 0};
      }
    }
    if (winner == nullptr || outranks(*recognizer, *winner)) {
      winner = recognizer;
    }
  }
  return {GestureArenaError::None, winner == nullptr ? GestureRecognizerId{} : winner->id,
          winner == nullptr ? 0 : claim_count - 1};
}

const GestureRecognizer *GestureArena::find(GestureRecognizerId id) const noexcept {
  for (std::size_t index = 0; index < recognizer_count_; ++index) {
    if (recognizers_[index].id == id) {
      return &recognizers_[index];
    }
  }
  return nullptr;
}

} // namespace nebula::experimental::input_hosted
