#pragma once

#include <algorithm>
#include <charconv>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

namespace nebula::frontend {

enum class ExternalEscapeState : std::uint8_t { Unspecified, NoEscape, MayEscape, Unknown };

struct ExternalEscapeContract {
  bool has_annotations = false;
  bool has_return_contract = false;
  bool returns_fresh = false;
  std::vector<bool> return_depends_on_param;
  std::vector<ExternalEscapeState> param_states;
  std::vector<std::string> errors;
};

inline std::optional<std::size_t> parse_external_contract_index(std::string_view digits) {
  if (digits.empty()) return std::nullopt;
  std::size_t value = 0;
  const auto* end = digits.data() + digits.size();
  const auto [next, error] = std::from_chars(digits.data(), end, value);
  if (error != std::errc{} || next != end) return std::nullopt;
  return value;
}

struct ExternalParamAnnotation {
  std::string_view digits;
  ExternalEscapeState state;
};

// Recognize the annotation before parsing the index. A malformed index in a
// known contract must produce a diagnostic, not turn into an unrelated tag.
inline std::optional<ExternalParamAnnotation> external_param_annotation(std::string_view text) {
  constexpr std::string_view prefix = "param";
  if (!text.starts_with(prefix)) return std::nullopt;
  text.remove_prefix(prefix.size());
  constexpr std::pair<std::string_view, ExternalEscapeState> suffixes[] = {
      {"_noescape", ExternalEscapeState::NoEscape},
      {"_may_escape", ExternalEscapeState::MayEscape},
      {"_escape_unknown", ExternalEscapeState::Unknown},
  };
  for (const auto& [suffix, state] : suffixes) {
    if (text.ends_with(suffix)) {
      return ExternalParamAnnotation{text.substr(0, text.size() - suffix.size()), state};
    }
  }
  return std::nullopt;
}

inline bool is_external_escape_contract_annotation(std::string_view annotation) {
  return annotation == "returns_fresh" || annotation.starts_with("returns_param") ||
         external_param_annotation(annotation).has_value();
}

inline ExternalEscapeContract parse_external_escape_contract(const std::vector<std::string>& annotations,
                                                             std::size_t param_count) {
  ExternalEscapeContract contract;
  contract.return_depends_on_param.assign(param_count, false);
  contract.param_states.assign(param_count, ExternalEscapeState::Unspecified);

  auto read_index = [&](std::string_view digits, std::string_view annotation) {
    const auto index = parse_external_contract_index(digits);
    if (!index) {
      contract.errors.push_back("invalid decimal parameter index in external escape contract: @" +
                                std::string(annotation));
    }
    return index;
  };
  auto push_missing_param = [&](std::string_view annotation) {
    contract.errors.push_back("external escape contract references a missing parameter: @" +
                              std::string(annotation));
  };
  auto push_conflict = [&](std::string_view detail) {
    contract.errors.push_back("conflicting external escape contract annotation: " +
                              std::string(detail));
  };
  auto set_param_state = [&](std::size_t index,
                             ExternalEscapeState state,
                             std::string_view annotation) {
    if (index >= contract.param_states.size()) {
      push_missing_param(annotation);
      return;
    }
    const ExternalEscapeState existing = contract.param_states[index];
    if (existing != ExternalEscapeState::Unspecified && existing != state) {
      push_conflict("@" + std::string(annotation));
      return;
    }
    contract.param_states[index] = state;
  };

  for (const auto& annotation : annotations) {
    if (annotation == "returns_fresh") {
      contract.has_annotations = true;
      contract.has_return_contract = true;
      if (contract.returns_fresh) continue;
      if (std::find(contract.return_depends_on_param.begin(),
                    contract.return_depends_on_param.end(),
                    true) != contract.return_depends_on_param.end()) {
        push_conflict("@returns_fresh");
        continue;
      }
      contract.returns_fresh = true;
      continue;
    }

    if (annotation.starts_with("returns_param")) {
      contract.has_annotations = true;
      contract.has_return_contract = true;
      const auto index = read_index(
          std::string_view(annotation).substr(std::string_view("returns_param").size()), annotation);
      if (!index) continue;
      if (*index >= contract.return_depends_on_param.size()) {
        push_missing_param(annotation);
        continue;
      }
      if (contract.returns_fresh) {
        push_conflict("@" + annotation);
        continue;
      }
      contract.return_depends_on_param[*index] = true;
      continue;
    }

    if (const auto param = external_param_annotation(annotation)) {
      contract.has_annotations = true;
      if (const auto index = read_index(param->digits, annotation)) {
        set_param_state(*index, param->state, annotation);
      }
    }
  }

  return contract;
}

} // namespace nebula::frontend
