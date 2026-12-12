#include "input_hosted/gesture_arena.hpp"
#include "test_support.hpp"

namespace uos = nebula::experimental::input_hosted;

namespace {

uos::TouchFrame actual_frame(std::uint64_t contact, uos::TouchPhase phase, std::uint64_t time) {
  uos::TouchFrame frame{};
  frame.actual[0] = {{contact}, phase, uos::TouchSampleKind::Actual, time, 10, 20};
  frame.actual_count = 1;
  return frame;
}

uos::GestureClaim claim(std::uint32_t recognizer, std::initializer_list<std::uint64_t> contacts) {
  uos::GestureClaim result{};
  result.recognizer = {recognizer};
  for (const std::uint64_t contact : contacts) {
    result.contacts[result.contact_count++] = {contact};
  }
  return result;
}

uos::GestureSequence sequence(std::initializer_list<std::uint64_t> contacts) {
  uos::GestureSequence result{};
  for (const std::uint64_t contact : contacts) {
    result.contacts[result.contact_count++] = {contact};
  }
  return result;
}

void test_contact_lifecycle_and_prediction(uos::test::Context &context) {
  uos::MobileTouchModel model;
  UOS_CHECK(context, model.apply(actual_frame(1, uos::TouchPhase::Began, 10)).error ==
                       uos::TouchError::None);
  UOS_CHECK(context, model.active_contacts() == 1);

  uos::TouchFrame predictions{};
  predictions.predicted[0] = {{1}, uos::TouchPhase::Moved, uos::TouchSampleKind::Predicted, 20, 11,
                              21};
  predictions.predicted[1] = {{1}, uos::TouchPhase::Moved, uos::TouchSampleKind::Predicted, 30, 12,
                              22};
  predictions.predicted_count = 2;
  UOS_CHECK(context, model.apply(predictions).error == uos::TouchError::None);
  UOS_CHECK(context, model.prediction_count({1}) == 2);

  uos::TouchFrame moved = actual_frame(1, uos::TouchPhase::Moved, 40);
  moved.coalesced[0] = {{1}, uos::TouchPhase::Moved, uos::TouchSampleKind::Coalesced, 20, 11, 21};
  moved.coalesced[1] = {{1}, uos::TouchPhase::Moved, uos::TouchSampleKind::Coalesced, 30, 12, 22};
  moved.coalesced_count = 2;
  moved.predicted[0] = {{1}, uos::TouchPhase::Moved, uos::TouchSampleKind::Predicted, 50, 14, 24};
  moved.predicted_count = 1;
  const auto moved_result = model.apply(moved);
  UOS_CHECK(context, moved_result.error == uos::TouchError::None);
  UOS_CHECK(context, moved_result.invalidated_predictions == 2);
  UOS_CHECK(context, model.prediction_count({1}) == 1);

  const auto ended = model.apply(actual_frame(1, uos::TouchPhase::Ended, 60));
  UOS_CHECK(context, ended.error == uos::TouchError::None);
  UOS_CHECK(context, ended.invalidated_predictions == 1);
  UOS_CHECK(context, model.active_contacts() == 0);
  UOS_CHECK(context, model.apply(actual_frame(1, uos::TouchPhase::Moved, 70)).error ==
                       uos::TouchError::LifecycleViolation);
}

void test_transactional_errors_and_bounds(uos::test::Context &context) {
  uos::MobileTouchModel model;
  uos::TouchFrame invalid{};
  invalid.actual[0] = {{1}, uos::TouchPhase::Began, uos::TouchSampleKind::Actual, 10, 0, 0};
  invalid.actual[1] = {{2}, uos::TouchPhase::Moved, uos::TouchSampleKind::Actual, 10, 0, 0};
  invalid.actual_count = 2;
  UOS_CHECK(context, model.apply(invalid).error == uos::TouchError::LifecycleViolation);
  UOS_CHECK(context, model.active_contacts() == 0);

  invalid = actual_frame(1, static_cast<uos::TouchPhase>(255), 10);
  UOS_CHECK(context, model.apply(invalid).error == uos::TouchError::InvalidEnum);
  invalid = {};
  invalid.actual_count = invalid.actual.size() + 1;
  UOS_CHECK(context, model.apply(invalid).error == uos::TouchError::FrameLimit);

  uos::TouchFrame full{};
  for (std::size_t index = 0; index < full.actual.size(); ++index) {
    full.actual[index] = {
      {index + 1}, uos::TouchPhase::Began, uos::TouchSampleKind::Actual, 10, 0, 0};
  }
  full.actual_count = full.actual.size();
  UOS_CHECK(context, model.apply(full).error == uos::TouchError::None);
  UOS_CHECK(context, model.apply(actual_frame(99, uos::TouchPhase::Began, 20)).error ==
                       uos::TouchError::ContactLimit);
  UOS_CHECK(context, model.cancel_all(10).error == uos::TouchError::TimestampRegression);
  const auto cancelled = model.cancel_all(20);
  UOS_CHECK(context, cancelled.error == uos::TouchError::None);
  UOS_CHECK(context, cancelled.count == uos::MobileTouchModel::kMaxContacts);
  UOS_CHECK(context, model.active_contacts() == 0);
  UOS_CHECK(context, model.cancel_all(0).error == uos::TouchError::MissingIdentity);
}

void test_historical_prediction_and_core_conversion(uos::test::Context &context) {
  uos::MobileTouchModel model;
  UOS_CHECK(context, model.apply(actual_frame(7, uos::TouchPhase::Began, 100)).error ==
                       uos::TouchError::None);
  uos::TouchFrame stale{};
  stale.predicted[0] = {{7}, uos::TouchPhase::Moved, uos::TouchSampleKind::Predicted, 100, 0, 0};
  stale.predicted_count = 1;
  UOS_CHECK(context, model.apply(stale).error == uos::TouchError::PredictionOutOfRange);

  uos::TouchFrame too_many{};
  for (std::size_t index = 0; index < 5; ++index) {
    too_many.predicted[index] = {
      {7}, uos::TouchPhase::Moved, uos::TouchSampleKind::Predicted, 110 + index, 0, 0};
  }
  too_many.predicted_count = 5;
  UOS_CHECK(context, model.apply(too_many).error == uos::TouchError::PredictionLimit);
  UOS_CHECK(context, model.prediction_count({7}) == 0);

  uos::TouchFrame bad_history = actual_frame(7, uos::TouchPhase::Moved, 120);
  bad_history.coalesced[0] = {{7}, uos::TouchPhase::Moved, uos::TouchSampleKind::Coalesced, 100, 0,
                              0};
  bad_history.coalesced_count = 1;
  UOS_CHECK(context, model.apply(bad_history).error == uos::TouchError::HistoricalSampleOutOfRange);

  uos::TouchFrame duplicate_terminal = actual_frame(7, uos::TouchPhase::Moved, 120);
  duplicate_terminal.coalesced[0] = {
    {7}, uos::TouchPhase::Moved, uos::TouchSampleKind::Coalesced, 120, 0, 0};
  duplicate_terminal.coalesced_count = 1;
  UOS_CHECK(context,
            model.apply(duplicate_terminal).error == uos::TouchError::HistoricalSampleOutOfRange);

  const uos::TouchSample sample{
    {7}, uos::TouchPhase::Moved, uos::TouchSampleKind::Predicted, 130, 1, 2};
  const auto converted =
    uos::make_input_event(sample, {{1}, 1, {2}, {3}, {4}, uos::InputSource::Physical});
  UOS_CHECK(context, converted.has_value());
  UOS_CHECK(context, converted->kind == uos::EventKind::Touch);
  UOS_CHECK(context, converted->sample_kind == uos::SampleKind::Predicted);
  auto invalid_sample = sample;
  invalid_sample.phase = static_cast<uos::TouchPhase>(255);
  UOS_CHECK(context, !uos::make_input_event(invalid_sample,
                                            {{1}, 1, {2}, {3}, {4}, uos::InputSource::Physical})
                        .has_value());
  invalid_sample = sample;
  invalid_sample.phase = uos::TouchPhase::Began;
  UOS_CHECK(context, !uos::make_input_event(invalid_sample,
                                            {{1}, 1, {2}, {3}, {4}, uos::InputSource::Physical})
                        .has_value());
}

void test_terminal_frames_accept_strictly_older_coalesced_moves(uos::test::Context &context) {
  for (const uos::TouchPhase terminal : {uos::TouchPhase::Ended, uos::TouchPhase::Cancelled}) {
    uos::MobileTouchModel model;
    UOS_CHECK(context, model.apply(actual_frame(7, uos::TouchPhase::Began, 10)).error ==
                         uos::TouchError::None);

    uos::TouchFrame frame = actual_frame(7, terminal, 40);
    frame.coalesced[0] = {{7}, uos::TouchPhase::Moved, uos::TouchSampleKind::Coalesced, 20, 11, 21};
    frame.coalesced[1] = {{7}, uos::TouchPhase::Moved, uos::TouchSampleKind::Coalesced, 30, 12, 22};
    frame.coalesced_count = 2;
    UOS_CHECK(context, model.apply(frame).error == uos::TouchError::None);
    UOS_CHECK(context, model.active_contacts() == 0);
    UOS_CHECK(context, model.apply(actual_frame(7, terminal, 50)).error ==
                         uos::TouchError::LifecycleViolation);
  }

  uos::MobileTouchModel begun;
  uos::TouchFrame begun_with_history = actual_frame(8, uos::TouchPhase::Began, 20);
  begun_with_history.coalesced[0] = {
    {8}, uos::TouchPhase::Moved, uos::TouchSampleKind::Coalesced, 10, 0, 0};
  begun_with_history.coalesced_count = 1;
  UOS_CHECK(context,
            begun.apply(begun_with_history).error == uos::TouchError::HistoricalSampleOutOfRange);
  UOS_CHECK(context, begun.active_contacts() == 0);

  uos::MobileTouchModel inactive;
  uos::TouchFrame inactive_terminal = actual_frame(10, uos::TouchPhase::Ended, 20);
  inactive_terminal.coalesced[0] = {
    {10}, uos::TouchPhase::Moved, uos::TouchSampleKind::Coalesced, 10, 0, 0};
  inactive_terminal.coalesced_count = 1;
  UOS_CHECK(context,
            inactive.apply(inactive_terminal).error == uos::TouchError::LifecycleViolation);
  UOS_CHECK(context, inactive.active_contacts() == 0);

  uos::MobileTouchModel ordering;
  UOS_CHECK(context, ordering.apply(actual_frame(9, uos::TouchPhase::Began, 10)).error ==
                       uos::TouchError::None);
  uos::TouchFrame duplicate_terminal = actual_frame(9, uos::TouchPhase::Ended, 40);
  duplicate_terminal.coalesced[0] = {
    {9}, uos::TouchPhase::Moved, uos::TouchSampleKind::Coalesced, 40, 0, 0};
  duplicate_terminal.coalesced_count = 1;
  UOS_CHECK(context, ordering.apply(duplicate_terminal).error ==
                       uos::TouchError::HistoricalSampleOutOfRange);
  UOS_CHECK(context, ordering.active_contacts() == 1);
}

void test_prediction_invalidation_is_contact_scoped(uos::test::Context &context) {
  uos::MobileTouchModel model;
  uos::TouchFrame began{};
  began.actual[0] = {{1}, uos::TouchPhase::Began, uos::TouchSampleKind::Actual, 10, 0, 0};
  began.actual[1] = {{2}, uos::TouchPhase::Began, uos::TouchSampleKind::Actual, 10, 0, 0};
  began.actual_count = 2;
  UOS_CHECK(context, model.apply(began).error == uos::TouchError::None);

  uos::TouchFrame predicted{};
  predicted.predicted[0] = {{1}, uos::TouchPhase::Moved, uos::TouchSampleKind::Predicted, 30, 1, 1};
  predicted.predicted[1] = {{2}, uos::TouchPhase::Moved, uos::TouchSampleKind::Predicted, 30, 2, 2};
  predicted.predicted_count = 2;
  UOS_CHECK(context, model.apply(predicted).error == uos::TouchError::None);

  const auto moved = model.apply(actual_frame(1, uos::TouchPhase::Moved, 20));
  UOS_CHECK(context, moved.error == uos::TouchError::None);
  UOS_CHECK(context, moved.invalidated_predictions == 1);
  UOS_CHECK(context, model.prediction_count({1}) == 0);
  UOS_CHECK(context, model.prediction_count({2}) == 1);
}

void test_full_capacity_turnover_is_frame_order_independent(uos::test::Context &context) {
  const auto fill = [&](uos::MobileTouchModel &model) {
    uos::TouchFrame frame{};
    for (std::size_t index = 0; index < frame.actual.size(); ++index) {
      frame.actual[index] = {
        {index + 1}, uos::TouchPhase::Began, uos::TouchSampleKind::Actual, 10, 0, 0};
    }
    frame.actual_count = frame.actual.size();
    UOS_CHECK(context, model.apply(frame).error == uos::TouchError::None);
  };

  const auto turnover = [](bool terminal_first) {
    uos::TouchFrame frame{};
    const uos::TouchSample terminal{
      {1}, uos::TouchPhase::Ended, uos::TouchSampleKind::Actual, 20, 0, 0};
    const uos::TouchSample began{{99}, uos::TouchPhase::Began, uos::TouchSampleKind::Actual, 20, 0,
                                 0};
    frame.actual[terminal_first ? 0 : 1] = terminal;
    frame.actual[terminal_first ? 1 : 0] = began;
    frame.actual_count = 2;
    return frame;
  };

  uos::MobileTouchModel began_first;
  uos::MobileTouchModel terminal_first;
  fill(began_first);
  fill(terminal_first);
  UOS_CHECK(context, began_first.apply(turnover(false)).error == uos::TouchError::None);
  UOS_CHECK(context, terminal_first.apply(turnover(true)).error == uos::TouchError::None);
  UOS_CHECK(context, began_first.active_contacts() == uos::MobileTouchModel::kMaxContacts);
  UOS_CHECK(context, terminal_first.active_contacts() == uos::MobileTouchModel::kMaxContacts);
  UOS_CHECK(context, began_first.apply(actual_frame(1, uos::TouchPhase::Moved, 30)).error ==
                       uos::TouchError::LifecycleViolation);
  UOS_CHECK(context, terminal_first.apply(actual_frame(1, uos::TouchPhase::Moved, 30)).error ==
                       uos::TouchError::LifecycleViolation);
  UOS_CHECK(context, began_first.apply(actual_frame(99, uos::TouchPhase::Moved, 30)).error ==
                       uos::TouchError::None);
  UOS_CHECK(context, terminal_first.apply(actual_frame(99, uos::TouchPhase::Moved, 30)).error ==
                       uos::TouchError::None);

  uos::MobileTouchModel overcommitted;
  fill(overcommitted);
  uos::TouchFrame prediction{};
  prediction.predicted[0] = {{1}, uos::TouchPhase::Moved, uos::TouchSampleKind::Predicted, 15, 0,
                             0};
  prediction.predicted_count = 1;
  UOS_CHECK(context, overcommitted.apply(prediction).error == uos::TouchError::None);

  uos::TouchFrame too_many{};
  too_many.actual[0] = {{99}, uos::TouchPhase::Began, uos::TouchSampleKind::Actual, 20, 0, 0};
  too_many.actual[1] = {{1}, uos::TouchPhase::Ended, uos::TouchSampleKind::Actual, 20, 0, 0};
  too_many.actual[2] = {{100}, uos::TouchPhase::Began, uos::TouchSampleKind::Actual, 20, 0, 0};
  too_many.actual_count = 3;
  const auto rejected = overcommitted.apply(too_many);
  UOS_CHECK(context, rejected.error == uos::TouchError::ContactLimit);
  UOS_CHECK(context, rejected.invalidated_predictions == 0);
  UOS_CHECK(context, overcommitted.active_contacts() == uos::MobileTouchModel::kMaxContacts);
  UOS_CHECK(context, overcommitted.prediction_count({1}) == 1);
  UOS_CHECK(context, overcommitted.apply(actual_frame(1, uos::TouchPhase::Moved, 20)).error ==
                       uos::TouchError::None);
  UOS_CHECK(context, overcommitted.apply(actual_frame(99, uos::TouchPhase::Moved, 30)).error ==
                       uos::TouchError::LifecycleViolation);
}

void test_gesture_sequence_isolation_and_multitouch(uos::test::Context &context) {
  uos::GestureArena arena;
  UOS_CHECK(context,
            arena.register_recognizer({{9}, static_cast<uos::GestureKind>(255), 0, false}) ==
              uos::GestureArenaError::InvalidRecognizer);
  UOS_CHECK(context, arena.register_recognizer({{2}, uos::GestureKind::Tap, 5, false}) ==
                       uos::GestureArenaError::None);
  UOS_CHECK(context, arena.register_recognizer({{1}, uos::GestureKind::SystemEdge, 0, true}) ==
                       uos::GestureArenaError::None);
  arena.freeze();

  std::array<uos::GestureClaim, uos::GestureArena::kMaxClaims> claims{};
  claims[0] = claim(2, {10});
  claims[1] = claim(1, {10});
  const auto first = arena.resolve(sequence({10}), claims, 2);
  UOS_CHECK(context, first.error == uos::GestureArenaError::None);
  UOS_CHECK(context, first.winner == uos::GestureRecognizerId{1});

  claims = {};
  claims[0] = claim(2, {20});
  const auto independent = arena.resolve(sequence({20}), claims, 1);
  UOS_CHECK(context, independent.winner == uos::GestureRecognizerId{2});
  claims[0] = claim(2, {21});
  UOS_CHECK(context,
            arena.resolve(sequence({20}), claims, 1).error == uos::GestureArenaError::InvalidClaim);

  uos::GestureArena pinch_arena;
  UOS_CHECK(context, pinch_arena.register_recognizer({{3}, uos::GestureKind::Pinch, 1, false}) ==
                       uos::GestureArenaError::None);
  pinch_arena.freeze();
  claims = {};
  claims[0] = claim(3, {2, 1});
  UOS_CHECK(context,
            pinch_arena.resolve(sequence({1, 2}), claims, 1).winner == uos::GestureRecognizerId{3});
  claims[0] = claim(3, {1, 1});
  UOS_CHECK(context, pinch_arena.resolve(sequence({1, 2}), claims, 1).error ==
                       uos::GestureArenaError::InvalidClaim);
  claims[0] = claim(3, {1});
  UOS_CHECK(context, pinch_arena.resolve(sequence({1}), claims, 1).error ==
                       uos::GestureArenaError::InvalidClaim);
}

} // namespace

int main() {
  uos::test::Context context;
  test_contact_lifecycle_and_prediction(context);
  test_transactional_errors_and_bounds(context);
  test_historical_prediction_and_core_conversion(context);
  test_terminal_frames_accept_strictly_older_coalesced_moves(context);
  test_prediction_invalidation_is_contact_scoped(context);
  test_full_capacity_turnover_is_frame_order_independent(context);
  test_gesture_sequence_isolation_and_multitouch(context);
  return context.result();
}
