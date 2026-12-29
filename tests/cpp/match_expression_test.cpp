#include "frontend/ast.hpp"
#include "frontend/typed_ast.hpp"
#include "nir/ir.hpp"

#include <cstdlib>
#include <iostream>
#include <memory>
#include <utility>
#include <variant>

namespace {

template <typename Expr, typename Arm> bool check_match() {
  Expr expression;
  if (!std::holds_alternative<typename Expr::IntLit>(expression.node))
    return false;

  typename Expr::Match match;
  match.subject = std::make_unique<Expr>();
  auto arm = std::make_unique<Arm>();
  arm->value = std::make_unique<Expr>();
  arm->value->node = typename Expr::IntLit{42};
  match.arms.push_back(std::move(arm));
  expression.node = std::move(match);

  Expr moved = std::move(expression);
  const auto &result = std::get<typename Expr::Match>(moved.node);
  if (!result.subject || result.arms.size() != 1 || !result.arms.front() ||
      !result.arms.front()->value) {
    return false;
  }
  const auto *value = std::get_if<typename Expr::IntLit>(&result.arms.front()->value->node);
  return value && value->value == 42;
}

} // namespace

int main() {
  using nebula::frontend::Stmt;
  Stmt statement;
  const auto *initial = std::get_if<Stmt::Let>(&statement.node);
  if (!initial || initial->value || initial->is_ref || initial->shared || !initial->name.empty()) {
    std::cerr << "unexpected initial statement storage or borrow mode\n";
    return EXIT_FAILURE;
  }

  if (!check_match<nebula::frontend::Expr, nebula::frontend::MatchExprArm>() ||
      !check_match<nebula::frontend::TExpr, nebula::frontend::TMatchExprArm>() ||
      !check_match<nebula::nir::Expr, nebula::nir::MatchExprArm>()) {
    std::cerr << "match expression lost its subject or arm when moved\n";
    return EXIT_FAILURE;
  }
  return EXIT_SUCCESS;
}
