#include "input_hosted/desktop.hpp"

#include <algorithm>

namespace nebula::experimental::input_hosted {
namespace {

[[nodiscard]] constexpr ShortcutModifiers bit(ShortcutModifier value) noexcept {
  return static_cast<ShortcutModifiers>(value);
}

inline constexpr ShortcutModifiers kKnownModifiers =
  bit(ShortcutModifier::Shift) | bit(ShortcutModifier::Alt) | bit(ShortcutModifier::Primary) |
  bit(ShortcutModifier::Secondary);

[[nodiscard]] constexpr bool valid_modifiers(ShortcutModifiers value) noexcept {
  return (value & static_cast<ShortcutModifiers>(~kKnownModifiers)) == 0;
}

[[nodiscard]] constexpr int scope_precedence(BindingScope scope) noexcept {
  switch (scope) {
  case BindingScope::Application:
    return 0;
  case BindingScope::Surface:
    return 1;
  case BindingScope::FocusedResponder:
    return 2;
  case BindingScope::Modal:
    return 3;
  }
  return -1;
}

[[nodiscard]] bool binding_matches_context(const ShortcutBinding &binding,
                                           const ShortcutContext &context) noexcept {
  if (context.modal != 0) {
    return binding.scope == BindingScope::Modal && binding.scope_target == context.modal;
  }
  switch (binding.scope) {
  case BindingScope::Application:
    return binding.scope_target == 0;
  case BindingScope::Surface:
    return binding.scope_target == context.surface.value;
  case BindingScope::FocusedResponder:
    return context.focused_responder != 0 && binding.scope_target == context.focused_responder;
  case BindingScope::Modal:
    return false;
  }
  return false;
}

} // namespace

std::optional<ShortcutModifiers> normalize_modifiers(NativeModifiers native,
                                                     DesktopPlatform platform) noexcept {
  if (platform != DesktopPlatform::Apple && platform != DesktopPlatform::Other) {
    return std::nullopt;
  }
  ShortcutModifiers result = 0;
  if (native.shift) {
    result |= bit(ShortcutModifier::Shift);
  }
  if (native.alt) {
    result |= bit(ShortcutModifier::Alt);
  }
  const bool primary = platform == DesktopPlatform::Apple ? native.meta : native.control;
  const bool secondary = platform == DesktopPlatform::Apple ? native.control : native.meta;
  if (primary) {
    result |= bit(ShortcutModifier::Primary);
  }
  if (secondary) {
    result |= bit(ShortcutModifier::Secondary);
  }
  return result;
}

TextError copy_utf8_text(std::string_view source, FixedUtf8Text &out) noexcept {
  if (source.size() > kDesktopTextCapacity) {
    return TextError::TooLarge;
  }
  if (!valid_utf8(source)) {
    return TextError::InvalidUtf8;
  }
  FixedUtf8Text replacement{};
  std::copy(source.begin(), source.end(), replacement.bytes_.begin());
  replacement.size_ = source.size();
  out = replacement;
  return TextError::None;
}

TextEventError validate_text_event(const TextInputEvent &event) noexcept {
  switch (event.kind) {
  case TextEventKind::TextCommitted:
  case TextEventKind::CompositionBegan:
  case TextEventKind::CompositionUpdated:
  case TextEventKind::CompositionCommitted:
  case TextEventKind::CompositionCancelled:
    break;
  default:
    return TextEventError::InvalidCompositionId;
  }
  const bool composition_event = event.kind != TextEventKind::TextCommitted;
  if (composition_event != (event.composition_id != 0)) {
    return TextEventError::InvalidCompositionId;
  }
  if ((event.kind == TextEventKind::CompositionBegan ||
       event.kind == TextEventKind::CompositionCancelled) &&
      !event.text.view().empty()) {
    return TextEventError::UnexpectedText;
  }
  return TextEventError::None;
}

DesktopConfigError DesktopShortcutResolver::register_command(CommandDefinition command) noexcept {
  if (frozen_) {
    return DesktopConfigError::Frozen;
  }
  if (command.id.value == 0) {
    return DesktopConfigError::InvalidCommand;
  }
  if (command.repeat != RepeatPolicy::Never && command.repeat != RepeatPolicy::KeyRepeat) {
    return DesktopConfigError::InvalidCommand;
  }
  if (find_command(command.id) != nullptr) {
    return DesktopConfigError::DuplicateCommand;
  }
  if (command_count_ == kMaxCommands) {
    return DesktopConfigError::CommandLimit;
  }
  commands_[command_count_++] = command;
  return DesktopConfigError::None;
}

DesktopConfigError DesktopShortcutResolver::register_binding(ShortcutBinding binding) noexcept {
  if (frozen_) {
    return DesktopConfigError::Frozen;
  }
  if (find_command(binding.command) == nullptr) {
    return DesktopConfigError::UnknownCommand;
  }
  if (!valid_modifiers(binding.modifiers)) {
    return DesktopConfigError::InvalidBinding;
  }
  switch (binding.scope) {
  case BindingScope::Application:
  case BindingScope::Surface:
  case BindingScope::FocusedResponder:
  case BindingScope::Modal:
    break;
  default:
    return DesktopConfigError::InvalidBinding;
  }
  const bool application_target =
    binding.scope == BindingScope::Application && binding.scope_target == 0;
  const bool contextual_target =
    binding.scope != BindingScope::Application && binding.scope_target != 0;
  if (binding.usage.value == 0 || (!application_target && !contextual_target)) {
    return DesktopConfigError::InvalidBinding;
  }
  for (std::size_t index = 0; index < binding_count_; ++index) {
    const ShortcutBinding &existing = bindings_[index];
    if (existing.usage == binding.usage && existing.modifiers == binding.modifiers &&
        existing.scope == binding.scope && existing.scope_target == binding.scope_target) {
      return DesktopConfigError::BindingConflict;
    }
  }
  if (binding_count_ == kMaxBindings) {
    return DesktopConfigError::BindingLimit;
  }
  bindings_[binding_count_++] = binding;
  return DesktopConfigError::None;
}

ShortcutResolution DesktopShortcutResolver::resolve(const PhysicalKeyEvent &event,
                                                    const ShortcutContext &context) const noexcept {
  if (!frozen_) {
    return {ShortcutResolveStatus::NotFrozen, {}};
  }
  if (event.usage.value == 0 || context.surface.value == 0 || !valid_modifiers(event.modifiers) ||
      (event.transition != KeyTransition::Down && event.transition != KeyTransition::Up)) {
    return {ShortcutResolveStatus::InvalidInput, {}};
  }
  if (event.transition == KeyTransition::Up) {
    return {ShortcutResolveStatus::NoMatch, {}};
  }

  const ShortcutBinding *best = nullptr;
  int best_precedence = -1;
  bool conflict = false;
  for (std::size_t index = 0; index < binding_count_; ++index) {
    const ShortcutBinding &candidate = bindings_[index];
    if (candidate.usage != event.usage || candidate.modifiers != event.modifiers ||
        !binding_matches_context(candidate, context) ||
        (context.composition_active && !candidate.allowed_during_composition)) {
      continue;
    }
    const int precedence = scope_precedence(candidate.scope);
    if (precedence > best_precedence) {
      best = &candidate;
      best_precedence = precedence;
      conflict = false;
    } else if (precedence == best_precedence) {
      conflict = true;
    }
  }
  if (conflict) {
    return {ShortcutResolveStatus::Conflict, {}};
  }
  if (best == nullptr) {
    return {ShortcutResolveStatus::NoMatch, {}};
  }
  const CommandDefinition *command = find_command(best->command);
  if (event.repeat && command->repeat == RepeatPolicy::Never) {
    return {ShortcutResolveStatus::RepeatSuppressed, best->command};
  }
  return {ShortcutResolveStatus::Command, best->command};
}

const CommandDefinition *DesktopShortcutResolver::find_command(CommandId id) const noexcept {
  for (std::size_t index = 0; index < command_count_; ++index) {
    if (commands_[index].id == id) {
      return &commands_[index];
    }
  }
  return nullptr;
}

} // namespace nebula::experimental::input_hosted
