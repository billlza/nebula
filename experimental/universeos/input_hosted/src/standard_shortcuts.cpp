#include "input_hosted/standard_shortcuts.hpp"

#include <array>

namespace nebula::experimental::input_hosted {
namespace {

[[nodiscard]] constexpr ShortcutModifiers modifier(ShortcutModifier value) noexcept {
  return static_cast<ShortcutModifiers>(value);
}

inline constexpr ShortcutModifiers kPrimary = modifier(ShortcutModifier::Primary);
inline constexpr ShortcutModifiers kShiftPrimary = modifier(ShortcutModifier::Shift) | kPrimary;
inline constexpr ShortcutModifiers kPrimarySecondary =
  kPrimary | modifier(ShortcutModifier::Secondary);

struct CommandSpec {
  StandardCommand command;
  RepeatPolicy repeat;
};

inline constexpr std::array<CommandSpec, 19> kCommands{{
  {StandardCommand::NewDocument, RepeatPolicy::Never},
  {StandardCommand::Open, RepeatPolicy::Never},
  {StandardCommand::Close, RepeatPolicy::Never},
  {StandardCommand::Save, RepeatPolicy::Never},
  {StandardCommand::SaveAs, RepeatPolicy::Never},
  {StandardCommand::Print, RepeatPolicy::Never},
  {StandardCommand::Quit, RepeatPolicy::Never},
  {StandardCommand::Undo, RepeatPolicy::Never},
  {StandardCommand::Redo, RepeatPolicy::Never},
  {StandardCommand::Cut, RepeatPolicy::Never},
  {StandardCommand::Copy, RepeatPolicy::Never},
  {StandardCommand::Paste, RepeatPolicy::Never},
  {StandardCommand::SelectAll, RepeatPolicy::Never},
  {StandardCommand::Find, RepeatPolicy::Never},
  {StandardCommand::FindNext, RepeatPolicy::KeyRepeat},
  {StandardCommand::HideApplication, RepeatPolicy::Never},
  {StandardCommand::MinimizeWindow, RepeatPolicy::Never},
  {StandardCommand::ToggleFullScreen, RepeatPolicy::Never},
  {StandardCommand::Preferences, RepeatPolicy::Never},
}};

struct BindingSpec {
  StandardCommand command;
  KeyUsage StandardShortcutKeyMap::*key;
  ShortcutModifiers modifiers;
};

inline constexpr std::array<BindingSpec, 19> kBindings{{
  {StandardCommand::NewDocument, &StandardShortcutKeyMap::n, kPrimary},
  {StandardCommand::Open, &StandardShortcutKeyMap::o, kPrimary},
  {StandardCommand::Close, &StandardShortcutKeyMap::w, kPrimary},
  {StandardCommand::Save, &StandardShortcutKeyMap::s, kPrimary},
  {StandardCommand::SaveAs, &StandardShortcutKeyMap::s, kShiftPrimary},
  {StandardCommand::Print, &StandardShortcutKeyMap::p, kPrimary},
  {StandardCommand::Quit, &StandardShortcutKeyMap::q, kPrimary},
  {StandardCommand::Undo, &StandardShortcutKeyMap::z, kPrimary},
  {StandardCommand::Redo, &StandardShortcutKeyMap::z, kShiftPrimary},
  {StandardCommand::Cut, &StandardShortcutKeyMap::x, kPrimary},
  {StandardCommand::Copy, &StandardShortcutKeyMap::c, kPrimary},
  {StandardCommand::Paste, &StandardShortcutKeyMap::v, kPrimary},
  {StandardCommand::SelectAll, &StandardShortcutKeyMap::a, kPrimary},
  {StandardCommand::Find, &StandardShortcutKeyMap::f, kPrimary},
  {StandardCommand::FindNext, &StandardShortcutKeyMap::g, kPrimary},
  {StandardCommand::HideApplication, &StandardShortcutKeyMap::h, kPrimary},
  {StandardCommand::MinimizeWindow, &StandardShortcutKeyMap::m, kPrimary},
  {StandardCommand::ToggleFullScreen, &StandardShortcutKeyMap::f, kPrimarySecondary},
  {StandardCommand::Preferences, &StandardShortcutKeyMap::comma, kPrimary},
}};

} // namespace

std::string_view standard_command_name(StandardCommand command) noexcept {
  switch (command) {
  case StandardCommand::NewDocument:
    return "file.new";
  case StandardCommand::Open:
    return "file.open";
  case StandardCommand::Close:
    return "window.close";
  case StandardCommand::Save:
    return "file.save";
  case StandardCommand::SaveAs:
    return "file.save-as";
  case StandardCommand::Print:
    return "file.print";
  case StandardCommand::Quit:
    return "application.quit";
  case StandardCommand::Undo:
    return "edit.undo";
  case StandardCommand::Redo:
    return "edit.redo";
  case StandardCommand::Cut:
    return "edit.cut";
  case StandardCommand::Copy:
    return "edit.copy";
  case StandardCommand::Paste:
    return "edit.paste";
  case StandardCommand::SelectAll:
    return "edit.select-all";
  case StandardCommand::Find:
    return "edit.find";
  case StandardCommand::FindNext:
    return "edit.find-next";
  case StandardCommand::HideApplication:
    return "application.hide";
  case StandardCommand::MinimizeWindow:
    return "window.minimize";
  case StandardCommand::ToggleFullScreen:
    return "window.toggle-full-screen";
  case StandardCommand::Preferences:
    return "application.preferences";
  }
  return {};
}

DesktopConfigError install_standard_shortcuts(DesktopShortcutResolver &resolver,
                                              const StandardShortcutKeyMap &keys) noexcept {
  DesktopShortcutResolver candidate = resolver;
  for (const CommandSpec &spec : kCommands) {
    const DesktopConfigError error =
      candidate.register_command({command_id(spec.command), spec.repeat});
    if (error != DesktopConfigError::None) {
      return error;
    }
  }
  for (const BindingSpec &spec : kBindings) {
    const DesktopConfigError error =
      candidate.register_binding({command_id(spec.command), keys.*(spec.key), spec.modifiers,
                                  BindingScope::Application, 0, false});
    if (error != DesktopConfigError::None) {
      return error;
    }
  }
  resolver = candidate;
  return DesktopConfigError::None;
}

} // namespace nebula::experimental::input_hosted
