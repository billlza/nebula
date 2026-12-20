#pragma once

#include "frontend/typed_ast.hpp"
#include "nir/ir.hpp"

namespace nebula::nir {

inline PrefixKind lower_prefix(nebula::frontend::Expr::PrefixKind k) {
  switch (k) {
  case nebula::frontend::Expr::PrefixKind::Shared: return PrefixKind::Shared;
  case nebula::frontend::Expr::PrefixKind::Unique: return PrefixKind::Unique;
  case nebula::frontend::Expr::PrefixKind::Heap: return PrefixKind::Heap;
  case nebula::frontend::Expr::PrefixKind::Promote: return PrefixKind::Promote;
  }
  return PrefixKind::Heap;
}

inline BinOp lower_binop(nebula::frontend::Expr::BinOp op) {
  switch (op) {
  case nebula::frontend::Expr::BinOp::Add: return BinOp::Add;
  case nebula::frontend::Expr::BinOp::Sub: return BinOp::Sub;
  case nebula::frontend::Expr::BinOp::Mul: return BinOp::Mul;
  case nebula::frontend::Expr::BinOp::Div: return BinOp::Div;
  case nebula::frontend::Expr::BinOp::Mod: return BinOp::Mod;
  case nebula::frontend::Expr::BinOp::Eq: return BinOp::Eq;
  case nebula::frontend::Expr::BinOp::Ne: return BinOp::Ne;
  case nebula::frontend::Expr::BinOp::Lt: return BinOp::Lt;
  case nebula::frontend::Expr::BinOp::Lte: return BinOp::Lte;
  case nebula::frontend::Expr::BinOp::Gt: return BinOp::Gt;
  case nebula::frontend::Expr::BinOp::Gte: return BinOp::Gte;
  case nebula::frontend::Expr::BinOp::And: return BinOp::And;
  case nebula::frontend::Expr::BinOp::Or: return BinOp::Or;
  }
  return BinOp::Add;
}

inline UnaryOp lower_unary_op(nebula::frontend::Expr::UnaryOp op) {
  switch (op) {
  case nebula::frontend::Expr::UnaryOp::Not: return UnaryOp::Not;
  }
  return UnaryOp::Not;
}

inline CallKind lower_call_kind(nebula::frontend::TExpr::CallKind kind) {
  switch (kind) {
  case nebula::frontend::TExpr::CallKind::Direct: return CallKind::Direct;
  case nebula::frontend::TExpr::CallKind::Indirect: return CallKind::Indirect;
  }
  return CallKind::Direct;
}

} // namespace nebula::nir
