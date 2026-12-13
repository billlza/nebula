#pragma once

#include "frontend/ast.hpp"

#include <variant>

namespace nebula::frontend::formatting {

inline bool is_prefix(const Expr &expr) {
  return std::holds_alternative<Expr::Await>(expr.node) ||
         std::holds_alternative<Expr::Prefix>(expr.node) ||
         std::holds_alternative<Expr::Unary>(expr.node);
}

// At statement scope match expressions need a group to distinguish them
// from a match statement. A postfix expression may start with a group too.
inline bool starts_with_group(const Stmt &stmt) {
  const auto *value = std::get_if<Stmt::ExprStmt>(&stmt.node);
  if (!value || !stmt.annotations.empty()) return false;
  const Expr *start = value->expr.get();
  for (;;) {
    if (const auto *field = std::get_if<Expr::Field>(&start->node))
      start = field->base.get();
    else if (const auto *call = std::get_if<Expr::MethodCall>(&start->node))
      start = call->base.get();
    else if (const auto *attempt = std::get_if<Expr::Try>(&start->node))
      start = attempt->inner.get();
    else
      break;
  }
  return std::holds_alternative<Expr::Binary>(start->node) ||
         std::holds_alternative<Expr::Match>(start->node) ||
         (start != value->expr.get() && is_prefix(*start));
}

// Whitespace cannot separate a bare identifier or member name from a
// following argument list. Prefix operators leave their operand exposed.
inline bool can_take_arguments(const Expr &expr) {
  if (const auto *awaited = std::get_if<Expr::Await>(&expr.node))
    return can_take_arguments(*awaited->inner);
  if (const auto *prefix = std::get_if<Expr::Prefix>(&expr.node))
    return can_take_arguments(*prefix->inner);
  if (const auto *unary = std::get_if<Expr::Unary>(&expr.node))
    return can_take_arguments(*unary->inner);
  return std::holds_alternative<Expr::Name>(expr.node) ||
         std::holds_alternative<Expr::Field>(expr.node);
}

} // namespace nebula::frontend::formatting
