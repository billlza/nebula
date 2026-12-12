#pragma once

#include "input_hosted/core_event.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string_view>

namespace nebula::experimental::input_hosted {

struct CommandId {
  std::uint32_t value{0};
  friend constexpr bool operator==(CommandId, CommandId) = default;
};

struct KeyUsage {
  std::uint32_t value{0};
  friend constexpr bool operator==(KeyUsage, KeyUsage) = default;
};

enum class DesktopPlatform : std::uint8_t {
  Apple,
  Other,
};

struct NativeModifiers {
  bool shift{false};
  bool alt{false};
  bool control{false};
  bool meta{false};
};

enum class ShortcutModifier : std::uint8_t {
  Shift = 1U << 0U,
  Alt = 1U << 1U,
  Primary = 1U << 2U,
  Secondary = 1U << 3U,
};

using ShortcutModifiers = std::uint8_t;

[[nodiscard]] std::optional<ShortcutModifiers>
normalize_modifiers(NativeModifiers native, DesktopPlatform platform) noexcept;

enum class KeyTransition : std::uint8_t {
  Down,
  Up,
};

struct PhysicalKeyEvent {
  KeyUsage usage{};
  ShortcutModifiers modifiers{0};
  KeyTransition transition{KeyTransition::Down};
  bool repeat{false};
};

inline constexpr std::size_t kDesktopTextCapacity = kCoreTextCapacity;

enum class TextError : std::uint8_t;

class FixedUtf8Text {
public:
  [[nodiscard]] std::string_view view() const noexcept { return {bytes_.data(), size_}; }

private:
  friend TextError copy_utf8_text(std::string_view, FixedUtf8Text &) noexcept;
  std::array<char, kDesktopTextCapacity> bytes_{};
  std::size_t size_{0};
};

enum class TextError : std::uint8_t {
  None,
  TooLarge,
  InvalidUtf8,
};

[[nodiscard]] TextError copy_utf8_text(std::string_view source, FixedUtf8Text &out) noexcept;

enum class TextEventKind : std::uint8_t {
  TextCommitted,
  CompositionBegan,
  CompositionUpdated,
  CompositionCommitted,
  CompositionCancelled,
};

struct TextInputEvent {
  TextEventKind kind{TextEventKind::TextCommitted};
  std::uint64_t composition_id{0};
  FixedUtf8Text text{};
};

enum class TextEventError : std::uint8_t {
  None,
  InvalidCompositionId,
  UnexpectedText,
};

[[nodiscard]] TextEventError validate_text_event(const TextInputEvent &event) noexcept;

enum class RepeatPolicy : std::uint8_t {
  Never,
  KeyRepeat,
};

struct CommandDefinition {
  CommandId id{};
  RepeatPolicy repeat{RepeatPolicy::Never};
};

enum class BindingScope : std::uint8_t {
  Application,
  Surface,
  FocusedResponder,
  Modal,
};

struct ShortcutBinding {
  CommandId command{};
  KeyUsage usage{};
  ShortcutModifiers modifiers{0};
  BindingScope scope{BindingScope::Application};
  std::uint64_t scope_target{0};
  bool allowed_during_composition{false};
};

struct ShortcutContext {
  SurfaceId surface{};
  std::uint64_t focused_responder{0};
  std::uint64_t modal{0};
  bool composition_active{false};
};

enum class DesktopConfigError : std::uint8_t {
  None,
  Frozen,
  InvalidCommand,
  DuplicateCommand,
  CommandLimit,
  UnknownCommand,
  InvalidBinding,
  BindingConflict,
  BindingLimit,
};

enum class ShortcutResolveStatus : std::uint8_t {
  Command,
  NoMatch,
  RepeatSuppressed,
  Conflict,
  NotFrozen,
  InvalidInput,
};

struct ShortcutResolution {
  ShortcutResolveStatus status{ShortcutResolveStatus::NoMatch};
  CommandId command{};
};

class DesktopShortcutResolver {
public:
  static constexpr std::size_t kMaxCommands = 64;
  static constexpr std::size_t kMaxBindings = 128;

  [[nodiscard]] DesktopConfigError register_command(CommandDefinition command) noexcept;
  [[nodiscard]] DesktopConfigError register_binding(ShortcutBinding binding) noexcept;
  void freeze() noexcept { frozen_ = true; }

  [[nodiscard]] ShortcutResolution resolve(const PhysicalKeyEvent &event,
                                           const ShortcutContext &context) const noexcept;

private:
  [[nodiscard]] const CommandDefinition *find_command(CommandId id) const noexcept;

  std::array<CommandDefinition, kMaxCommands> commands_{};
  std::array<ShortcutBinding, kMaxBindings> bindings_{};
  std::size_t command_count_{0};
  std::size_t binding_count_{0};
  bool frozen_{false};
};

} // namespace nebula::experimental::input_hosted
