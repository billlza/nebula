#pragma once

#include "frontend/ast.hpp"

#include <cstddef>
#include <string>
#include <type_traits>
#include <variant>

namespace nebula::frontend::formatting {

inline std::string format_pattern(const Pattern& pattern) {
  return std::visit(
      [&](const auto& n) -> std::string {
        using N = std::decay_t<decltype(n)>;
        if constexpr (std::is_same_v<N, Pattern::Wildcard>) {
          return "_";
        } else if constexpr (std::is_same_v<N, Pattern::Binding>) {
          return n.name;
        } else if constexpr (std::is_same_v<N, Pattern::BoolLit>) {
          return n.value ? "true" : "false";
        } else if constexpr (std::is_same_v<N, Pattern::Struct>) {
          std::string out = "{ ";
          for (const auto& field : n.fields) {
            if (&field != &n.fields.front()) out += ", ";
            out += field.name;
            const auto* binding = std::get_if<Pattern::Binding>(&field.value->node);
            if (!binding || binding->name != field.name) out += ": " + format_pattern(*field.value);
          }
          return out + " }";
        } else {
          static_assert(std::is_same_v<N, Pattern::Variant>, "unhandled formatter pattern");
          if (!n.parentheses) return n.name;
          return n.name + "(" + (n.payload ? format_pattern(*n.payload) : "") + ")";
        }
      },
      pattern.node);
}

} // namespace nebula::frontend::formatting
