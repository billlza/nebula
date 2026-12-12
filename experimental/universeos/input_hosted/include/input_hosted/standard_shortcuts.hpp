#pragma once

#include "input_hosted/desktop.hpp"

#include <cstdint>
#include <string_view>

namespace nebula::experimental::input_hosted {

// Stable semantic commands shared by menus, command palettes, accessibility,
// and shortcut bindings. These values describe actions, not native key codes.
enum class StandardCommand : std::uint32_t {
  NewDocument = 0x1001,
  Open = 0x1002,
  Close = 0x1003,
  Save = 0x1004,
  SaveAs = 0x1005,
  Print = 0x1006,
  Quit = 0x1007,
  Undo = 0x1008,
  Redo = 0x1009,
  Cut = 0x100A,
  Copy = 0x100B,
  Paste = 0x100C,
  SelectAll = 0x100D,
  Find = 0x100E,
  FindNext = 0x100F,
  HideApplication = 0x1010,
  MinimizeWindow = 0x1011,
  ToggleFullScreen = 0x1012,
  Preferences = 0x1013,
};

[[nodiscard]] constexpr CommandId command_id(StandardCommand command) noexcept {
  return {static_cast<std::uint32_t>(command)};
}

[[nodiscard]] std::string_view standard_command_name(StandardCommand command) noexcept;

// A platform adapter resolves these semantic shortcut glyphs through its
// active keyboard layout. The shared command layer never embeds Apple/native
// scan codes and therefore keeps physical-key decoding outside policy.
struct StandardShortcutKeyMap {
  KeyUsage a{};
  KeyUsage c{};
  KeyUsage comma{};
  KeyUsage f{};
  KeyUsage g{};
  KeyUsage h{};
  KeyUsage m{};
  KeyUsage n{};
  KeyUsage o{};
  KeyUsage p{};
  KeyUsage q{};
  KeyUsage s{};
  KeyUsage v{};
  KeyUsage w{};
  KeyUsage x{};
  KeyUsage z{};
};

// Installs the macOS-inspired semantic desktop catalog transactionally. The
// resolver remains mutable so applications can add their own commands before
// freezing it. Primary maps to Command on Apple and Control elsewhere;
// Secondary maps to Control on Apple and the platform's secondary modifier.
[[nodiscard]] DesktopConfigError
install_standard_shortcuts(DesktopShortcutResolver &resolver,
                           const StandardShortcutKeyMap &keys) noexcept;

} // namespace nebula::experimental::input_hosted
