#pragma once

#include "frontend/ast.hpp"

#include <sstream>
#include <string>
#include <type_traits>
#include <variant>

namespace nebula::frontend {

inline std::string describe_expr_brief(const Expr& expr, int depth = 0) {
  if (depth >= 3) return "<expr>";
  return std::visit(
      [&](auto&& node) -> std::string {
        using N = std::decay_t<decltype(node)>;
        if constexpr (std::is_same_v<N, Expr::IntLit>) {
          return std::to_string(node.value);
        } else if constexpr (std::is_same_v<N, Expr::FloatLit>) {
          std::ostringstream out;
          out << node.value;
          return out.str();
        } else if constexpr (std::is_same_v<N, Expr::BoolLit>) {
          return node.value ? "true" : "false";
        } else if constexpr (std::is_same_v<N, Expr::StringLit>) {
          return "\"...\"";
        } else if constexpr (std::is_same_v<N, Expr::Name>) {
          return node.ident;
        } else if constexpr (std::is_same_v<N, Expr::Call>) {
          return node.callee + (node.args.empty() ? "()" : "(...)");
        } else if constexpr (std::is_same_v<N, Expr::Field>) {
          return describe_expr_brief(*node.base, depth + 1) + "." + node.field;
        } else if constexpr (std::is_same_v<N, Expr::MethodCall>) {
          return describe_expr_brief(*node.base, depth + 1) + "." + node.method +
                 (node.args.empty() ? "()" : "(...)");
        } else if constexpr (std::is_same_v<N, Expr::Binary>) {
          return "(" + describe_expr_brief(*node.lhs, depth + 1) + " ...)";
        } else if constexpr (std::is_same_v<N, Expr::Unary>) {
          return "!" + describe_expr_brief(*node.inner, depth + 1);
        } else if constexpr (std::is_same_v<N, Expr::Prefix>) {
          return describe_expr_brief(*node.inner, depth + 1);
        } else if constexpr (std::is_same_v<N, Expr::Try>) {
          return describe_expr_brief(*node.inner, depth + 1) + "?";
        } else if constexpr (std::is_same_v<N, Expr::Await>) {
          return "await " + describe_expr_brief(*node.inner, depth + 1);
        }
        return "<expr>";
      },
      expr.node);
}

} // namespace nebula::frontend
