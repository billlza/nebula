#pragma once

#include "frontend/ast.hpp"
#include "frontend/decimal.hpp"
#include "frontend/errors.hpp"
#include "frontend/token.hpp"
#include <charconv>
#include <cstdint>
#include <optional>
#include <string_view>
#include <utility>

namespace nebula::frontend::parser_values {

inline std::optional<Expr::BinOp> binop(TokenKind op) {
  switch (op) {
  case TokenKind::Plus: return Expr::BinOp::Add;
  case TokenKind::Minus: return Expr::BinOp::Sub;
  case TokenKind::Star: return Expr::BinOp::Mul;
  case TokenKind::Slash: return Expr::BinOp::Div;
  case TokenKind::Percent: return Expr::BinOp::Mod;
  case TokenKind::EqualEqual: return Expr::BinOp::Eq;
  case TokenKind::BangEqual: return Expr::BinOp::Ne;
  case TokenKind::Less: return Expr::BinOp::Lt;
  case TokenKind::LessEqual: return Expr::BinOp::Lte;
  case TokenKind::Greater: return Expr::BinOp::Gt;
  case TokenKind::GreaterEqual: return Expr::BinOp::Gte;
  case TokenKind::AmpAmp: return Expr::BinOp::And;
  case TokenKind::PipePipe: return Expr::BinOp::Or;
  default: return std::nullopt;
  }
}

inline std::optional<Expr::BinOp> compound_to_binop(TokenKind kind) {
  switch (kind) {
  case TokenKind::PlusEqual: return Expr::BinOp::Add;
  case TokenKind::MinusEqual: return Expr::BinOp::Sub;
  case TokenKind::StarEqual: return Expr::BinOp::Mul;
  case TokenKind::SlashEqual: return Expr::BinOp::Div;
  case TokenKind::PercentEqual: return Expr::BinOp::Mod;
  default: return std::nullopt;
  }
}

inline ExprPtr make_var_name_expr(const Token& name) {
  auto lhs = std::make_unique<Expr>();
  lhs->span = name.span;
  lhs->node = Expr::Name{name.lexeme};
  return lhs;
}

inline Span make_span(const SourcePos& start, const SourcePos& end, const SourcePath& source_path) {
  return Span{start, end, source_path};
}

inline ExprPtr make_field_expr(ExprPtr base, const Token& member) {
  auto lhs = std::make_unique<Expr>();
  lhs->span = make_span(base->span.start, member.span.end, base->span.source_path);
  lhs->node = Expr::Field{std::move(base), member.lexeme, member.span};
  return lhs;
}

inline ExprPtr make_binary_expr(Expr::BinOp op, ExprPtr lhs, ExprPtr rhs) {
  auto out = std::make_unique<Expr>();
  out->span = make_span(lhs->span.start, rhs->span.end, lhs->span.source_path);
  out->node = Expr::Binary{op, std::move(lhs), std::move(rhs)};
  return out;
}

inline ExprPtr make_int_lit_expr(std::int64_t value, Span span) {
  auto out = std::make_unique<Expr>();
  Expr::IntLit lit;
  lit.value = value;
  out->span = span;
  out->node = lit;
  return out;
}

inline ExprPtr make_inclusive_range_end(ExprPtr end_expr) {
  auto one = make_int_lit_expr(1, end_expr->span);
  return make_binary_expr(Expr::BinOp::Add, std::move(end_expr), std::move(one));
}

inline std::int64_t parse_int_literal(const Token& t) {
  std::string_view s = t.lexeme;
  int base = 10;
  if (s.starts_with("0x") || s.starts_with("0X")) base = 16;
  if (s.starts_with("0b") || s.starts_with("0B")) base = 2;
  if (s.starts_with("0o") || s.starts_with("0O")) base = 8;
  if (base != 10) s.remove_prefix(2);
  if (s.empty()) throw ParseError("expected digit in numeric literal", t.span);
  std::int64_t value = 0;
  const auto [end, error] = std::from_chars(s.data(), s.data() + s.size(), value, base);
  if (error == std::errc::result_out_of_range) throw ParseError("integer literal out of range", t.span);
  if (error != std::errc{} || end != s.data() + s.size()) {
    throw ParseError("invalid digit in numeric literal", t.span);
  }
  return value;
}

inline double parse_float_literal(const Token& t) {
  double value = 0.0;
  const auto error = parse_decimal(t.lexeme, value);
  if (error == std::errc::result_out_of_range) {
    throw ParseError("floating-point literal out of range", t.span);
  }
  if (error != std::errc{}) {
    throw ParseError("invalid floating-point literal", t.span);
  }
  return value;
}

} // namespace nebula::frontend::parser_values
