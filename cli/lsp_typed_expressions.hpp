#pragma once

#include "frontend/typed_ast.hpp"

#include <type_traits>
#include <variant>

namespace nebula::cli::lsp {

using frontend::TBlock;
using frontend::TExpr;
using frontend::TStmt;

template <typename Fn>
void visit_typed_exprs(const TExpr& expr, Fn&& fn) {
  fn(expr);
  std::visit(
      [&](auto&& node) {
        using N = std::decay_t<decltype(node)>;
        if constexpr (std::is_same_v<N, TExpr::Closure>) {
          for (const auto& capture : node.captures) visit_typed_exprs(*capture, fn);
        } else if constexpr (std::is_same_v<N, TExpr::TempFieldRef>) {
          visit_typed_exprs(*node.base, fn);
        } else if constexpr (std::is_same_v<N, TExpr::EnumIsVariant> ||
                             std::is_same_v<N, TExpr::EnumPayload>) {
          visit_typed_exprs(*node.subject, fn);
        } else if constexpr (std::is_same_v<N, TExpr::Unary> ||
                             std::is_same_v<N, TExpr::Prefix> ||
                             std::is_same_v<N, TExpr::Try> ||
                             std::is_same_v<N, TExpr::Await>) {
          visit_typed_exprs(*node.inner, fn);
        } else if constexpr (std::is_same_v<N, TExpr::Construct> || std::is_same_v<N, TExpr::Call>) {
          for (const auto& arg : node.args) visit_typed_exprs(*arg, fn);
        } else if constexpr (std::is_same_v<N, TExpr::Binary>) {
          visit_typed_exprs(*node.lhs, fn);
          visit_typed_exprs(*node.rhs, fn);
        } else if constexpr (std::is_same_v<N, TExpr::Match>) {
          visit_typed_exprs(*node.subject, fn);
          for (const auto& arm : node.arms) {
            if (arm->guard) visit_typed_exprs(*arm->guard, fn);
            visit_typed_exprs(*arm->value, fn);
          }
        }
      },
      expr.node);
}

template <typename Fn>
void visit_typed_block_exprs(const TBlock& block, Fn&& fn);

template <typename Fn>
void visit_typed_stmt_exprs(const TStmt& stmt, Fn&& fn) {
  std::visit(
      [&](auto&& node) {
        using N = std::decay_t<decltype(node)>;
        if constexpr (std::is_same_v<N, TStmt::Declare>) {
        } else if constexpr (std::is_same_v<N, TStmt::Let>) {
          visit_typed_exprs(*node.value, fn);
        } else if constexpr (std::is_same_v<N, TStmt::Return>) {
          visit_typed_exprs(*node.value, fn);
        } else if constexpr (std::is_same_v<N, TStmt::ExprStmt>) {
          visit_typed_exprs(*node.expr, fn);
        } else if constexpr (std::is_same_v<N, TStmt::AssignVar>) {
          visit_typed_exprs(*node.value, fn);
        } else if constexpr (std::is_same_v<N, TStmt::AssignField>) {
          visit_typed_exprs(*node.value, fn);
        } else if constexpr (std::is_same_v<N, TStmt::Region>) {
          visit_typed_block_exprs(node.body, fn);
        } else if constexpr (std::is_same_v<N, TStmt::Unsafe>) {
          visit_typed_block_exprs(node.body, fn);
        } else if constexpr (std::is_same_v<N, TStmt::If>) {
          visit_typed_exprs(*node.cond, fn);
          visit_typed_block_exprs(node.then_body, fn);
          if (node.else_body.has_value()) visit_typed_block_exprs(*node.else_body, fn);
        } else if constexpr (std::is_same_v<N, TStmt::For>) {
          visit_typed_exprs(*node.start, fn);
          visit_typed_exprs(*node.end, fn);
          visit_typed_block_exprs(node.body, fn);
        } else if constexpr (std::is_same_v<N, TStmt::While>) {
          visit_typed_exprs(*node.cond, fn);
          visit_typed_block_exprs(node.body, fn);
        }
      },
      stmt.node);
}

template <typename Fn>
void visit_typed_block_exprs(const TBlock& block, Fn&& fn) {
  for (const auto& stmt : block.stmts) visit_typed_stmt_exprs(stmt, fn);
}

} // namespace nebula::cli::lsp
