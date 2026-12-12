#include "input_hosted/mobile.hpp"

namespace nebula::experimental::input_hosted {
namespace {

[[nodiscard]] bool valid_sample_identity(const TouchSample &sample) noexcept {
  return sample.contact.value != 0 && sample.capture_time_ns != 0;
}

[[nodiscard]] const TouchSample *find_actual(const TouchFrame &frame, ContactId contact) noexcept {
  for (std::size_t index = 0; index < frame.actual_count; ++index) {
    if (frame.actual[index].contact == contact) {
      return &frame.actual[index];
    }
  }
  return nullptr;
}

} // namespace

TouchFrameResult MobileTouchModel::apply(const TouchFrame &frame) noexcept {
  if (frame.actual_count > frame.actual.size() || frame.coalesced_count > frame.coalesced.size() ||
      frame.predicted_count > frame.predicted.size()) {
    return {TouchError::FrameLimit, 0, active_contacts()};
  }

  auto next = contacts_;
  for (std::size_t index = 0; index < frame.actual_count; ++index) {
    const TouchSample &sample = frame.actual[index];
    if (!valid_sample_identity(sample)) {
      return {TouchError::MissingIdentity, 0, active_contacts()};
    }
    if (sample.kind != TouchSampleKind::Actual) {
      return {TouchError::InvalidKind, 0, active_contacts()};
    }
    if (sample.phase != TouchPhase::Began && sample.phase != TouchPhase::Moved &&
        sample.phase != TouchPhase::Ended && sample.phase != TouchPhase::Cancelled) {
      return {TouchError::InvalidEnum, 0, active_contacts()};
    }
    for (std::size_t prior = 0; prior < index; ++prior) {
      if (frame.actual[prior].contact == sample.contact) {
        return {TouchError::DuplicateActual, 0, active_contacts()};
      }
    }

    const std::size_t old_slot = find_contact(contacts_, sample.contact);
    const bool was_active = old_slot != kMaxContacts && contacts_[old_slot].active;
    if ((sample.phase == TouchPhase::Began) == was_active) {
      return {TouchError::LifecycleViolation, 0, active_contacts()};
    }
    if (old_slot != kMaxContacts &&
        sample.capture_time_ns <= contacts_[old_slot].last_actual_time_ns) {
      return {TouchError::TimestampRegression, 0, active_contacts()};
    }
  }

  std::size_t invalidated_predictions = 0;
  const auto commit_actual = [&](const TouchSample &sample) noexcept {
    const std::size_t slot = find_or_free(next, sample.contact);
    if (slot == kMaxContacts) {
      return false;
    }
    ContactState &state = next[slot];
    invalidated_predictions += state.prediction_count;
    state.id = sample.contact;
    state.last_actual_time_ns = sample.capture_time_ns;
    state.prediction_count = 0;
    state.used = true;
    state.active = sample.phase == TouchPhase::Began || sample.phase == TouchPhase::Moved;
    return true;
  };

  // A frame is one transaction, not an ordered list of slot-allocation
  // commands. Apply existing contacts before new Began contacts so a terminal
  // event can release capacity in the same frame regardless of array order.
  // Existing inactive identities are reactivated before new identities so a
  // new contact cannot overwrite a slot reserved by another Began sample.
  for (std::size_t pass = 0; pass < 3; ++pass) {
    for (std::size_t index = 0; index < frame.actual_count; ++index) {
      const TouchSample &sample = frame.actual[index];
      const bool began = sample.phase == TouchPhase::Began;
      const bool known = find_contact(contacts_, sample.contact) != kMaxContacts;
      const bool selected = pass == 0 ? !began : (pass == 1 ? began && known : began && !known);
      if (selected && !commit_actual(sample)) {
        return {TouchError::ContactLimit, 0, active_contacts()};
      }
    }
  }

  std::array<std::uint64_t, kMaxContacts> last_historical_time{};
  for (std::size_t index = 0; index < frame.coalesced_count; ++index) {
    const TouchSample &sample = frame.coalesced[index];
    if (!valid_sample_identity(sample)) {
      return {TouchError::MissingIdentity, 0, active_contacts()};
    }
    if (sample.kind != TouchSampleKind::Coalesced || sample.phase != TouchPhase::Moved) {
      return {TouchError::InvalidKind, 0, active_contacts()};
    }
    const TouchSample *actual = find_actual(frame, sample.contact);
    const std::size_t old_slot = find_contact(contacts_, sample.contact);
    const bool historical_actual = actual != nullptr && (actual->phase == TouchPhase::Moved ||
                                                         actual->phase == TouchPhase::Ended ||
                                                         actual->phase == TouchPhase::Cancelled);
    if (!historical_actual || old_slot == kMaxContacts || !contacts_[old_slot].active ||
        sample.capture_time_ns <= contacts_[old_slot].last_actual_time_ns ||
        sample.capture_time_ns >= actual->capture_time_ns) {
      return {TouchError::HistoricalSampleOutOfRange, 0, active_contacts()};
    }
    if (last_historical_time[old_slot] != 0 &&
        sample.capture_time_ns <= last_historical_time[old_slot]) {
      return {TouchError::TimestampRegression, 0, active_contacts()};
    }
    last_historical_time[old_slot] = sample.capture_time_ns;
  }

  for (std::size_t index = 0; index < frame.predicted_count; ++index) {
    const TouchSample &sample = frame.predicted[index];
    if (!valid_sample_identity(sample)) {
      return {TouchError::MissingIdentity, 0, active_contacts()};
    }
    if (sample.kind != TouchSampleKind::Predicted || sample.phase != TouchPhase::Moved) {
      return {TouchError::InvalidKind, 0, active_contacts()};
    }
    const std::size_t slot = find_contact(next, sample.contact);
    if (slot == kMaxContacts || !next[slot].active ||
        sample.capture_time_ns <= next[slot].last_actual_time_ns) {
      return {TouchError::PredictionOutOfRange, 0, active_contacts()};
    }
    ContactState &state = next[slot];
    if (state.prediction_count == state.prediction_times.size()) {
      return {TouchError::PredictionLimit, 0, active_contacts()};
    }
    if (state.prediction_count != 0 &&
        sample.capture_time_ns <= state.prediction_times[state.prediction_count - 1]) {
      return {TouchError::TimestampRegression, 0, active_contacts()};
    }
    state.prediction_times[state.prediction_count++] = sample.capture_time_ns;
  }

  contacts_ = next;
  return {TouchError::None, invalidated_predictions, count_active(contacts_)};
}

TouchCancellationResult MobileTouchModel::cancel_all(std::uint64_t capture_time_ns) noexcept {
  TouchCancellationResult result{};
  if (capture_time_ns == 0) {
    return {TouchError::MissingIdentity, {}, 0};
  }
  for (ContactState &state : contacts_) {
    if (!state.used || !state.active) {
      continue;
    }
    if (capture_time_ns <= state.last_actual_time_ns) {
      return {TouchError::TimestampRegression, {}, 0};
    }
  }
  for (ContactState &state : contacts_) {
    if (!state.used || !state.active) {
      continue;
    }
    result.samples[result.count++] =
      TouchSample{state.id, TouchPhase::Cancelled, TouchSampleKind::Actual, capture_time_ns, 0, 0};
    state.last_actual_time_ns = capture_time_ns;
    state.prediction_count = 0;
    state.active = false;
  }
  return result;
}

std::size_t MobileTouchModel::active_contacts() const noexcept { return count_active(contacts_); }

std::size_t MobileTouchModel::prediction_count(ContactId contact) const noexcept {
  const std::size_t slot = find_contact(contacts_, contact);
  return slot == kMaxContacts ? 0 : contacts_[slot].prediction_count;
}

std::size_t MobileTouchModel::find_contact(const std::array<ContactState, kMaxContacts> &states,
                                           ContactId id) noexcept {
  for (std::size_t index = 0; index < states.size(); ++index) {
    if (states[index].used && states[index].id == id) {
      return index;
    }
  }
  return kMaxContacts;
}

std::size_t MobileTouchModel::find_or_free(const std::array<ContactState, kMaxContacts> &states,
                                           ContactId id) noexcept {
  const std::size_t existing = find_contact(states, id);
  if (existing != kMaxContacts) {
    return existing;
  }
  for (std::size_t index = 0; index < states.size(); ++index) {
    if (!states[index].used) {
      return index;
    }
  }
  for (std::size_t index = 0; index < states.size(); ++index) {
    if (!states[index].active) {
      return index;
    }
  }
  return kMaxContacts;
}

std::size_t
MobileTouchModel::count_active(const std::array<ContactState, kMaxContacts> &states) noexcept {
  std::size_t count = 0;
  for (const ContactState &state : states) {
    if (state.used && state.active) {
      ++count;
    }
  }
  return count;
}

std::optional<InputEvent> make_input_event(const TouchSample &sample,
                                           TouchEventContext context) noexcept {
  if (!valid_sample_identity(sample)) {
    return std::nullopt;
  }
  Lifecycle lifecycle = Lifecycle::Moved;
  switch (sample.phase) {
  case TouchPhase::Began:
    lifecycle = Lifecycle::Began;
    break;
  case TouchPhase::Moved:
    lifecycle = Lifecycle::Moved;
    break;
  case TouchPhase::Ended:
    lifecycle = Lifecycle::Ended;
    break;
  case TouchPhase::Cancelled:
    lifecycle = Lifecycle::Cancelled;
    break;
  default:
    return std::nullopt;
  }
  SampleKind kind = SampleKind::Actual;
  if (sample.kind == TouchSampleKind::Coalesced) {
    kind = SampleKind::CoalescedActual;
  } else if (sample.kind == TouchSampleKind::Predicted) {
    kind = SampleKind::Predicted;
  } else if (sample.kind != TouchSampleKind::Actual) {
    return std::nullopt;
  }
  if (sample.kind != TouchSampleKind::Actual && sample.phase != TouchPhase::Moved) {
    return std::nullopt;
  }
  return InputEvent{kInputEventSchemaVersion,
                    context.producer,
                    context.producer_sequence,
                    context.device,
                    context.surface,
                    StreamId{sample.contact.value},
                    context.trace,
                    sample.capture_time_ns,
                    context.source,
                    EventKind::Touch,
                    lifecycle,
                    kind,
                    TouchPayload{sample.x_subpixels, sample.y_subpixels, 0}};
}

} // namespace nebula::experimental::input_hosted
