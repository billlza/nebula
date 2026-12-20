#pragma once

#include "frontend/ast.hpp"

#include <cstddef>
#include <string>
#include <type_traits>
#include <variant>

namespace nebula::frontend::formatting {

inline std::string format_struct_binding_field(const StructBindingField& field) {
  if (field.skip) return field.field_name + ": _";
  if (field.binding_name.has_value() && *field.binding_name != field.field_name) {
    return field.field_name + ": " + *field.binding_name;
  }
  return field.field_name;
}

inline std::string format_pattern(const Pattern& pattern) {
  return std::visit(
      [&](auto&& n) -> std::string {
        using N = std::decay_t<decltype(n)>;
        if constexpr (std::is_same_v<N, Pattern::Wildcard>) {
          return "_";
        } else if constexpr (std::is_same_v<N, Pattern::BoolLit>) {
          return n.value ? "true" : "false";
        } else {
          static_assert(std::is_same_v<N, Pattern::Variant>, "unhandled formatter pattern");
          std::string out = n.name;
          if (n.payload.has_value()) {
            out += "(";
            std::visit(
                [&](auto&& payload) {
                  using P = std::decay_t<decltype(payload)>;
                  if constexpr (std::is_same_v<P, Pattern::Variant::EmptyPayload>) {
                  } else if constexpr (std::is_same_v<P, Pattern::Variant::BindingPayload>) {
                    out += payload.name;
                  } else if constexpr (std::is_same_v<P, Pattern::Variant::WildcardPayload>) {
                    out += "_";
                  } else if constexpr (std::is_same_v<P, Pattern::Variant::NestedPayload>) {
                    out += format_pattern(*payload);
                  } else {
                    static_assert(std::is_same_v<P, Pattern::Variant::StructPayload>);
                    out += "{ ";
                    for (std::size_t i = 0; i < payload.fields.size(); ++i) {
                      if (i) out += ", ";
                      out += format_struct_binding_field(payload.fields[i]);
                    }
                    out += " }";
                  }
                },
                *n.payload);
            out += ")";
          }
          return out;
        }
      },
      pattern.node);
}

} // namespace nebula::frontend::formatting
