#pragma once

#include "frontend/ast.hpp"
#include "frontend/token.hpp"

#include <stdexcept>

namespace nebula::frontend {

struct BinarySyntax {
  TokenKind token;
  int precedence;
};

// The parser and formatter must agree on which left operands can be
// written inline without changing the shape of a left-associative tree.
constexpr BinarySyntax binary_syntax(Expr::BinOp op) {
  using Op = Expr::BinOp;
  switch (op) {
  case Op::Or: return {TokenKind::PipePipe, 3};
  case Op::And: return {TokenKind::AmpAmp, 4};
  case Op::Eq: return {TokenKind::EqualEqual, 5};
  case Op::Ne: return {TokenKind::BangEqual, 5};
  case Op::Lt: return {TokenKind::Less, 6};
  case Op::Lte: return {TokenKind::LessEqual, 6};
  case Op::Gt: return {TokenKind::Greater, 6};
  case Op::Gte: return {TokenKind::GreaterEqual, 6};
  case Op::Add: return {TokenKind::Plus, 10};
  case Op::Sub: return {TokenKind::Minus, 10};
  case Op::Mul: return {TokenKind::Star, 20};
  case Op::Div: return {TokenKind::Slash, 20};
  case Op::Mod: return {TokenKind::Percent, 20};
  }
  throw std::logic_error("unknown binary operator");
}

} // namespace nebula::frontend
