#include "input_hosted/desktop.hpp"
#include "test_support.hpp"

#include <string>
#include <type_traits>

namespace uos = nebula::experimental::input_hosted;

namespace {

constexpr uos::ShortcutModifiers primary_modifier() {
  return static_cast<uos::ShortcutModifiers>(uos::ShortcutModifier::Primary);
}

uos::PhysicalKeyEvent key(std::uint32_t usage, bool repeat = false) {
  return {{usage}, primary_modifier(), uos::KeyTransition::Down, repeat};
}

void test_primary_and_text_ime_split(uos::test::Context &context) {
  static_assert(!std::is_convertible_v<uos::TextInputEvent, uos::PhysicalKeyEvent>);

  const auto apple =
    uos::normalize_modifiers({.shift = true, .meta = true}, uos::DesktopPlatform::Apple);
  const auto other =
    uos::normalize_modifiers({.shift = true, .control = true}, uos::DesktopPlatform::Other);
  UOS_CHECK(context, apple.has_value());
  UOS_CHECK(context, other.has_value());
  UOS_CHECK(context, apple == other);
  UOS_CHECK(context,
            !uos::normalize_modifiers({}, static_cast<uos::DesktopPlatform>(255)).has_value());

  uos::FixedUtf8Text text{};
  UOS_CHECK(context, uos::copy_utf8_text("输入", text) == uos::TextError::None);
  UOS_CHECK(context, text.view() == "输入");
  const std::string too_large(uos::kDesktopTextCapacity + 1, 'x');
  UOS_CHECK(context, uos::copy_utf8_text(too_large, text) == uos::TextError::TooLarge);
  UOS_CHECK(context, text.view() == "输入");
  const std::string invalid_utf8{"\xC0\xAF", 2};
  UOS_CHECK(context, uos::copy_utf8_text(invalid_utf8, text) == uos::TextError::InvalidUtf8);

  uos::TextInputEvent updated{uos::TextEventKind::CompositionUpdated, 7, text};
  UOS_CHECK(context, uos::validate_text_event(updated) == uos::TextEventError::None);
  updated.composition_id = 0;
  UOS_CHECK(context,
            uos::validate_text_event(updated) == uos::TextEventError::InvalidCompositionId);
  updated.kind = static_cast<uos::TextEventKind>(255);
  updated.composition_id = 7;
  UOS_CHECK(context,
            uos::validate_text_event(updated) == uos::TextEventError::InvalidCompositionId);

  uos::TextInputEvent began{uos::TextEventKind::CompositionBegan, 8, {}};
  UOS_CHECK(context, uos::validate_text_event(began) == uos::TextEventError::None);
  began.text = text;
  UOS_CHECK(context, uos::validate_text_event(began) == uos::TextEventError::UnexpectedText);
}

void test_configuration_errors(uos::test::Context &context) {
  uos::DesktopShortcutResolver resolver;
  UOS_CHECK(context, resolver.resolve(key(4), {{10}, 0, 0, false}).status ==
                       uos::ShortcutResolveStatus::NotFrozen);
  UOS_CHECK(context, resolver.register_command({{}, uos::RepeatPolicy::Never}) ==
                       uos::DesktopConfigError::InvalidCommand);
  UOS_CHECK(context, resolver.register_command({{1}, static_cast<uos::RepeatPolicy>(255)}) ==
                       uos::DesktopConfigError::InvalidCommand);
  UOS_CHECK(context, resolver.register_command({{1}, uos::RepeatPolicy::Never}) ==
                       uos::DesktopConfigError::None);
  UOS_CHECK(context, resolver.register_command({{1}, uos::RepeatPolicy::Never}) ==
                       uos::DesktopConfigError::DuplicateCommand);
  UOS_CHECK(context, resolver.register_binding(
                       {{2}, {4}, primary_modifier(), uos::BindingScope::Application, 0, false}) ==
                       uos::DesktopConfigError::UnknownCommand);
  UOS_CHECK(context,
            resolver.register_binding({{1}, {4}, 0x80, uos::BindingScope::Application, 0, false}) ==
              uos::DesktopConfigError::InvalidBinding);
  UOS_CHECK(context,
            resolver.register_binding(
              {{1}, {4}, primary_modifier(), static_cast<uos::BindingScope>(255), 9, false}) ==
              uos::DesktopConfigError::InvalidBinding);
  const uos::ShortcutBinding binding{{1}, {4},  primary_modifier(), uos::BindingScope::Application,
                                     0,   false};
  UOS_CHECK(context, resolver.register_binding(binding) == uos::DesktopConfigError::None);
  UOS_CHECK(context,
            resolver.register_binding(binding) == uos::DesktopConfigError::BindingConflict);
  resolver.freeze();
  UOS_CHECK(context, resolver.register_command({{2}, uos::RepeatPolicy::Never}) ==
                       uos::DesktopConfigError::Frozen);
  UOS_CHECK(context, resolver.register_binding(binding) == uos::DesktopConfigError::Frozen);
}

void test_scope_composition_and_repeat(uos::test::Context &context) {
  uos::DesktopShortcutResolver resolver;
  UOS_CHECK(context, resolver.register_command({{1}, uos::RepeatPolicy::Never}) ==
                       uos::DesktopConfigError::None);
  UOS_CHECK(context, resolver.register_command({{2}, uos::RepeatPolicy::KeyRepeat}) ==
                       uos::DesktopConfigError::None);
  UOS_CHECK(context, resolver.register_command({{3}, uos::RepeatPolicy::Never}) ==
                       uos::DesktopConfigError::None);
  UOS_CHECK(context, resolver.register_command({{4}, uos::RepeatPolicy::Never}) ==
                       uos::DesktopConfigError::None);

  const uos::ShortcutBinding bindings[] = {
    {{1}, {4}, primary_modifier(), uos::BindingScope::Application, 0, false},
    {{2}, {4}, primary_modifier(), uos::BindingScope::Surface, 10, false},
    {{3}, {4}, primary_modifier(), uos::BindingScope::FocusedResponder, 20, false},
    {{4}, {4}, primary_modifier(), uos::BindingScope::Modal, 30, false},
    {{2}, {5}, primary_modifier(), uos::BindingScope::Application, 0, true},
    {{1}, {6}, primary_modifier(), uos::BindingScope::Application, 0, false},
    {{2}, {7}, primary_modifier(), uos::BindingScope::Application, 0, false},
  };
  for (const uos::ShortcutBinding &binding : bindings) {
    UOS_CHECK(context, resolver.register_binding(binding) == uos::DesktopConfigError::None);
  }
  resolver.freeze();

  UOS_CHECK(context, resolver.resolve(key(4), {{10}, 20, 0, false}).command == uos::CommandId{3});
  UOS_CHECK(context, resolver.resolve(key(4), {{10}, 0, 0, false}).command == uos::CommandId{2});
  UOS_CHECK(context, resolver.resolve(key(4), {{11}, 0, 0, false}).command == uos::CommandId{1});
  UOS_CHECK(context, resolver.resolve(key(4), {{10}, 20, 30, false}).command == uos::CommandId{4});
  UOS_CHECK(context, resolver.resolve(key(4), {{10}, 20, 31, false}).status ==
                       uos::ShortcutResolveStatus::NoMatch);
  UOS_CHECK(context, resolver.resolve(key(4), {{10}, 20, 0, true}).status ==
                       uos::ShortcutResolveStatus::NoMatch);
  UOS_CHECK(context, resolver.resolve(key(5), {{10}, 20, 0, true}).command == uos::CommandId{2});
  UOS_CHECK(context, resolver.resolve(key(6, true), {{11}, 0, 0, false}).status ==
                       uos::ShortcutResolveStatus::RepeatSuppressed);
  UOS_CHECK(context, resolver.resolve(key(7, true), {{11}, 0, 0, false}).status ==
                       uos::ShortcutResolveStatus::Command);

  auto key_up = key(4);
  key_up.transition = uos::KeyTransition::Up;
  UOS_CHECK(context, resolver.resolve(key_up, {{10}, 20, 0, false}).status ==
                       uos::ShortcutResolveStatus::NoMatch);
  key_up.transition = static_cast<uos::KeyTransition>(255);
  UOS_CHECK(context, resolver.resolve(key_up, {{10}, 20, 0, false}).status ==
                       uos::ShortcutResolveStatus::InvalidInput);
  key_up.transition = uos::KeyTransition::Down;
  key_up.modifiers = 0x80;
  UOS_CHECK(context, resolver.resolve(key_up, {{10}, 20, 0, false}).status ==
                       uos::ShortcutResolveStatus::InvalidInput);
}

} // namespace

int main() {
  uos::test::Context context;
  test_primary_and_text_ime_split(context);
  test_configuration_errors(context);
  test_scope_composition_and_repeat(context);
  return context.result();
}
