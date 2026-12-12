#include "input_hosted/standard_shortcuts.hpp"
#include "test_support.hpp"

#include <array>
#include <string_view>

namespace uos = nebula::experimental::input_hosted;

namespace {

constexpr uos::StandardShortcutKeyMap key_map(std::uint32_t offset) {
  return {{offset + 1},  {offset + 2},  {offset + 3},  {offset + 4},  {offset + 5},  {offset + 6},
          {offset + 7},  {offset + 8},  {offset + 9},  {offset + 10}, {offset + 11}, {offset + 12},
          {offset + 13}, {offset + 14}, {offset + 15}, {offset + 16}};
}

constexpr uos::ShortcutModifiers modifiers(uos::ShortcutModifier first) {
  return static_cast<uos::ShortcutModifiers>(first);
}

constexpr uos::ShortcutModifiers modifiers(uos::ShortcutModifier first,
                                           uos::ShortcutModifier second) {
  return static_cast<uos::ShortcutModifiers>(first) | static_cast<uos::ShortcutModifiers>(second);
}

inline constexpr uos::ShortcutModifiers kPrimary = modifiers(uos::ShortcutModifier::Primary);
inline constexpr uos::ShortcutModifiers kShiftPrimary =
  modifiers(uos::ShortcutModifier::Shift, uos::ShortcutModifier::Primary);
inline constexpr uos::ShortcutModifiers kPrimarySecondary =
  modifiers(uos::ShortcutModifier::Primary, uos::ShortcutModifier::Secondary);

struct ExpectedBinding {
  uos::StandardCommand command;
  std::string_view name;
  uos::KeyUsage uos::StandardShortcutKeyMap::*key;
  uos::ShortcutModifiers modifiers;
};

inline constexpr std::array<ExpectedBinding, 19> kExpected{{
  {uos::StandardCommand::NewDocument, "file.new", &uos::StandardShortcutKeyMap::n, kPrimary},
  {uos::StandardCommand::Open, "file.open", &uos::StandardShortcutKeyMap::o, kPrimary},
  {uos::StandardCommand::Close, "window.close", &uos::StandardShortcutKeyMap::w, kPrimary},
  {uos::StandardCommand::Save, "file.save", &uos::StandardShortcutKeyMap::s, kPrimary},
  {uos::StandardCommand::SaveAs, "file.save-as", &uos::StandardShortcutKeyMap::s, kShiftPrimary},
  {uos::StandardCommand::Print, "file.print", &uos::StandardShortcutKeyMap::p, kPrimary},
  {uos::StandardCommand::Quit, "application.quit", &uos::StandardShortcutKeyMap::q, kPrimary},
  {uos::StandardCommand::Undo, "edit.undo", &uos::StandardShortcutKeyMap::z, kPrimary},
  {uos::StandardCommand::Redo, "edit.redo", &uos::StandardShortcutKeyMap::z, kShiftPrimary},
  {uos::StandardCommand::Cut, "edit.cut", &uos::StandardShortcutKeyMap::x, kPrimary},
  {uos::StandardCommand::Copy, "edit.copy", &uos::StandardShortcutKeyMap::c, kPrimary},
  {uos::StandardCommand::Paste, "edit.paste", &uos::StandardShortcutKeyMap::v, kPrimary},
  {uos::StandardCommand::SelectAll, "edit.select-all", &uos::StandardShortcutKeyMap::a, kPrimary},
  {uos::StandardCommand::Find, "edit.find", &uos::StandardShortcutKeyMap::f, kPrimary},
  {uos::StandardCommand::FindNext, "edit.find-next", &uos::StandardShortcutKeyMap::g, kPrimary},
  {uos::StandardCommand::HideApplication, "application.hide", &uos::StandardShortcutKeyMap::h,
   kPrimary},
  {uos::StandardCommand::MinimizeWindow, "window.minimize", &uos::StandardShortcutKeyMap::m,
   kPrimary},
  {uos::StandardCommand::ToggleFullScreen, "window.toggle-full-screen",
   &uos::StandardShortcutKeyMap::f, kPrimarySecondary},
  {uos::StandardCommand::Preferences, "application.preferences",
   &uos::StandardShortcutKeyMap::comma, kPrimary},
}};

uos::PhysicalKeyEvent key(uos::KeyUsage usage, uos::ShortcutModifiers key_modifiers,
                          bool repeat = false) {
  return {usage, key_modifiers, uos::KeyTransition::Down, repeat};
}

void assert_catalog(uos::test::Context &context, const uos::StandardShortcutKeyMap &keys) {
  uos::DesktopShortcutResolver resolver;
  UOS_CHECK(context,
            uos::install_standard_shortcuts(resolver, keys) == uos::DesktopConfigError::None);
  resolver.freeze();
  const uos::ShortcutContext shortcut_context{{1}, 0, 0, false};
  for (const ExpectedBinding &expected : kExpected) {
    UOS_CHECK(context, uos::standard_command_name(expected.command) == expected.name);
    const auto result =
      resolver.resolve(key(keys.*(expected.key), expected.modifiers), shortcut_context);
    UOS_CHECK(context, result.status == uos::ShortcutResolveStatus::Command);
    UOS_CHECK(context, result.command == uos::command_id(expected.command));
  }
}

void test_catalog_uses_platform_supplied_key_map(uos::test::Context &context) {
  // Unrelated ranges prove the implementation consumes the adapter mapping
  // instead of embedding one HID/native usage table.
  assert_catalog(context, key_map(100));
  assert_catalog(context, key_map(10'000));
  UOS_CHECK(context, uos::standard_command_name(static_cast<uos::StandardCommand>(0)).empty());

  const auto apple = uos::normalize_modifiers({.meta = true}, uos::DesktopPlatform::Apple);
  const auto other = uos::normalize_modifiers({.control = true}, uos::DesktopPlatform::Other);
  UOS_CHECK(context, apple.has_value() && other.has_value() && apple == other);
}

void test_repeat_policy(uos::test::Context &context) {
  const auto keys = key_map(200);
  uos::DesktopShortcutResolver resolver;
  UOS_CHECK(context,
            uos::install_standard_shortcuts(resolver, keys) == uos::DesktopConfigError::None);
  resolver.freeze();
  const uos::ShortcutContext shortcut_context{{1}, 0, 0, false};
  UOS_CHECK(context, resolver.resolve(key(keys.g, kPrimary, true), shortcut_context).status ==
                       uos::ShortcutResolveStatus::Command);
  UOS_CHECK(context, resolver.resolve(key(keys.c, kPrimary, true), shortcut_context).status ==
                       uos::ShortcutResolveStatus::RepeatSuppressed);
}

void test_install_is_transactional_and_extensible(uos::test::Context &context) {
  const auto valid_keys = key_map(300);
  auto conflicting_keys = valid_keys;
  conflicting_keys.c = conflicting_keys.a;
  uos::DesktopShortcutResolver resolver;
  UOS_CHECK(context, uos::install_standard_shortcuts(resolver, conflicting_keys) ==
                       uos::DesktopConfigError::BindingConflict);
  UOS_CHECK(context,
            resolver.register_command({uos::command_id(uos::StandardCommand::Copy),
                                       uos::RepeatPolicy::Never}) == uos::DesktopConfigError::None);

  uos::DesktopShortcutResolver extensible;
  UOS_CHECK(context, uos::install_standard_shortcuts(extensible, valid_keys) ==
                       uos::DesktopConfigError::None);
  UOS_CHECK(context, extensible.register_command({{0x2000}, uos::RepeatPolicy::Never}) ==
                       uos::DesktopConfigError::None);
  UOS_CHECK(context, uos::install_standard_shortcuts(extensible, valid_keys) ==
                       uos::DesktopConfigError::DuplicateCommand);
}

} // namespace

int main() {
  uos::test::Context context;
  test_catalog_uses_platform_supplied_key_map(context);
  test_repeat_policy(context);
  test_install_is_transactional_and_extensible(context);
  return context.result();
}
