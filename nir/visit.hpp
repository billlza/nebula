#pragma once

#include "nir/ir.hpp"

#include <type_traits>
#include <variant>

namespace nebula::nir {

// Structural traversal only. Passes that model control flow, binding scopes or
// side effects decide when to descend or join their own states.
template <typename Node, typename Visit>
void for_each_expr_child(const Node &node, const Visit &visit) {
  const auto child = [&](const ExprPtr &value) {
    if (value)
      visit(*value);
  };
  if constexpr (std::is_same_v<Node, Expr::Call> || std::is_same_v<Node, Expr::Construct>) {
    for (const auto &arg : node.args)
      child(arg);
  } else if constexpr (std::is_same_v<Node, Expr::Closure>) {
    for (const auto& capture : node.captures) child(capture);
  } else if constexpr (std::is_same_v<Node, Expr::TempFieldRef>) {
    child(node.base);
  } else if constexpr (std::is_same_v<Node, Expr::Binary>) {
    child(node.lhs);
    child(node.rhs);
  } else if constexpr (std::is_same_v<Node, Expr::Unary> || std::is_same_v<Node, Expr::Prefix> ||
                       std::is_same_v<Node, Expr::Await>) {
    child(node.inner);
  } else if constexpr (std::is_same_v<Node, Expr::EnumIsVariant> ||
                       std::is_same_v<Node, Expr::EnumPayload>) {
    child(node.subject);
  } else if constexpr (std::is_same_v<Node, Expr::Match>) {
    child(node.subject);
    for (const auto &arm : node.arms) {
      if (arm) {
        child(arm->guard);
        child(arm->value);
      }
    }
  } else {
    static_assert(std::is_same_v<Node, Expr::VarRef> || std::is_same_v<Node, Expr::FieldRef> ||
                  std::is_same_v<Node, Expr::StringLit> || std::is_same_v<Node, Expr::IntLit> ||
                  std::is_same_v<Node, Expr::BoolLit> || std::is_same_v<Node, Expr::FloatLit>);
  }
}

template <typename Visit> void walk_expr(const Expr &expr, const Visit &visit) {
  std::visit(
    [&](const auto &node) {
      visit(expr, node);
      for_each_expr_child(node, [&](const Expr &child) { walk_expr(child, visit); });
    },
    expr.node);
}

// Include indirect callees and arm declarations. Occurrence counting needs
// both, and treating declarations as mentions is conservative for liveness.
template <typename Visit> void visit_expr_vars(const Expr &expr, const Visit &visit) {
  walk_expr(expr, [&](const Expr &, const auto &node) {
    using N = std::decay_t<decltype(node)>;
    if constexpr (std::is_same_v<N, Expr::VarRef>) {
      visit(node.var);
    } else if constexpr (std::is_same_v<N, Expr::FieldRef>) {
      visit(node.base_var);
    } else if constexpr (std::is_same_v<N, Expr::Call>) {
      if (node.kind == CallKind::Indirect)
        visit(node.callee_var);
    } else if constexpr (std::is_same_v<N, Expr::Match>) {
      for (const auto &arm : node.arms) {
        if (!arm)
          continue;
        if (arm->payload_binding)
          visit(arm->payload_binding->var);
        for (const auto &field : arm->payload_struct_bindings)
          visit(field.binding.var);
      }
    }
  });
}

// A CFG statement owns only the expressions at its root. Nested blocks are
// separate nodes in the CFG and are traversed explicitly by tree-based passes.
template <typename VisitExpr, typename VisitBlock>
void visit_statement_parts(const Stmt &stmt, const VisitExpr &visit, const VisitBlock &block) {
  std::visit(
    [&](const auto &node) {
      using S = std::decay_t<decltype(node)>;
      if constexpr (std::is_same_v<S, Stmt::Let> || std::is_same_v<S, Stmt::AssignVar> ||
                    std::is_same_v<S, Stmt::AssignField> || std::is_same_v<S, Stmt::Return>) {
        if (node.value)
          visit(*node.value);
      } else if constexpr (std::is_same_v<S, Stmt::ExprStmt>) {
        if (node.expr)
          visit(*node.expr);
      } else if constexpr (std::is_same_v<S, Stmt::If>) {
        if (node.cond)
          visit(*node.cond);
        block(node.then_body);
        if (node.else_body)
          block(*node.else_body);
      } else if constexpr (std::is_same_v<S, Stmt::For>) {
        if (node.start)
          visit(*node.start);
        if (node.end)
          visit(*node.end);
        block(node.body);
      } else if constexpr (std::is_same_v<S, Stmt::While>) {
        if (node.cond)
          visit(*node.cond);
        block(node.body);
      } else if constexpr (std::is_same_v<S, Stmt::Region> || std::is_same_v<S, Stmt::Unsafe>) {
        block(node.body);
      } else {
        static_assert(std::is_same_v<S, Stmt::Declare> || std::is_same_v<S, Stmt::Break> ||
                      std::is_same_v<S, Stmt::Continue>);
      }
    },
    stmt.node);
}

template <typename Visit> void walk_block_exprs(const Block &block, const Visit &visit) {
  for (const auto &stmt : block.stmts) {
    visit_statement_parts(
      stmt, [&](const Expr &expr) { walk_expr(expr, visit); },
      [&](const Block &nested) { walk_block_exprs(nested, visit); });
  }
}

} // namespace nebula::nir
