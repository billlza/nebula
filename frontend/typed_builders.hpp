#pragma once

#include "frontend/typed_ast.hpp"
#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::frontend {

inline TExprPtr make_var_ref_expr(const std::string& name,
                                  Ty ty,
                                  Span span,
                                  LocalBindingId binding_id) {
  auto out = std::make_unique<TExpr>();
  out->span = span;
  out->ty = std::move(ty);
  out->node = TExpr::VarRef{name, std::nullopt, binding_id};
  return out;
}

inline TExprPtr make_not_expr(TExprPtr inner, Span span) {
  auto out = std::make_unique<TExpr>();
  out->span = span;
  out->ty = inner->ty.kind == Ty::Kind::Unknown ? Ty::Unknown() : Ty::Bool();
  TExpr::Unary unary;
  unary.op = Expr::UnaryOp::Not;
  unary.inner = std::move(inner);
  out->node = std::move(unary);
  return out;
}

inline TExprPtr make_enum_is_variant_expr(TExprPtr subject,
                                          const Ty& subject_ty,
                                          std::string variant_name,
                                          std::uint32_t variant_index,
                                          Span span) {
  auto out = std::make_unique<TExpr>();
  out->span = span;
  out->ty = Ty::Bool();
  out->node = TExpr::EnumIsVariant{std::move(subject), subject_ty.qualified_name,
                                   std::move(variant_name), variant_index};
  return out;
}

inline TExprPtr make_enum_payload_expr(TExprPtr subject,
                                       const Ty& subject_ty,
                                       Ty payload_ty,
                                       std::string variant_name,
                                       std::uint32_t variant_index,
                                       Span span) {
  auto out = std::make_unique<TExpr>();
  out->span = span;
  out->ty = std::move(payload_ty);
  out->node = TExpr::EnumPayload{std::move(subject), subject_ty.qualified_name,
                                 std::move(variant_name), variant_index};
  return out;
}

inline TExprPtr make_bool_lit_expr(bool value, Span span) {
  auto out = std::make_unique<TExpr>();
  out->span = span;
  out->ty = Ty::Bool();
  out->node = TExpr::BoolLit{value};
  return out;
}

inline TExprPtr make_int_lit_texpr(std::int64_t value, Span span) {
  auto out = std::make_unique<TExpr>();
  out->span = span;
  out->ty = Ty::Int();
  out->node = TExpr::IntLit{value};
  return out;
}

inline TExprPtr make_binary_expr(TExprPtr lhs,
                          Expr::BinOp op,
                          TExprPtr rhs,
                          Ty ty,
                          Span span) {
  auto out = std::make_unique<TExpr>();
  out->span = span;
  out->ty = std::move(ty);
  TExpr::Binary binary;
  binary.op = op;
  binary.lhs = std::move(lhs);
  binary.rhs = std::move(rhs);
  out->node = std::move(binary);
  return out;
}

inline TExprPtr make_construct_expr(const Ty& ty,
                             std::string variant_name,
                             std::uint32_t variant_index,
                             std::vector<TExprPtr> args,
                             Span span) {
  auto out = std::make_unique<TExpr>();
  out->span = span;
  out->ty = ty;
  out->node = TExpr::Construct{
      ty.name, ty.qualified_name, std::move(variant_name), variant_index, std::move(args)};
  return out;
}

inline TStmt make_let_stmt(std::string name,
                   Ty ty,
                   TExprPtr value,
                   Span span,
                   LocalBindingId binding_id = kInvalidLocalBindingId) {
  TStmt stmt;
  stmt.span = span;
  TStmt::Let let_stmt;
  let_stmt.name = std::move(name);
  let_stmt.ty = std::move(ty);
  let_stmt.value = std::move(value);
  let_stmt.binding_id = binding_id;
  stmt.node = std::move(let_stmt);
  return stmt;
}

// Mark the compiler-owned result before splitting ? into a test and
// projections. A source binding with a similar name is never eligible.
inline TStmt make_try_operand(std::string name, TExprPtr value, Span span, LocalBindingId id) {
  if (auto* call = std::get_if<TExpr::Call>(&value->node)) call->immediate_try = true;
  // Read the type before moving value, regardless of argument evaluation order.
  Ty type = value->ty;
  return make_let_stmt(std::move(name), std::move(type), std::move(value), span, id);
}

inline TStmt make_declare_stmt(std::string name,
                       Ty ty,
                       Span span,
                       LocalBindingId binding_id = kInvalidLocalBindingId) {
  TStmt stmt;
  stmt.span = span;
  TStmt::Declare declare;
  declare.name = std::move(name);
  declare.ty = std::move(ty);
  declare.binding_id = binding_id;
  stmt.node = std::move(declare);
  return stmt;
}

inline TStmt make_assign_var_stmt(std::string name,
                           Ty ty,
                           TExprPtr value,
                           Span span,
                           LocalBindingId binding_id = kInvalidLocalBindingId) {
  TStmt stmt;
  stmt.span = span;
  TStmt::AssignVar assign;
  assign.name = std::move(name);
  assign.ty = std::move(ty);
  assign.value = std::move(value);
  assign.binding_id = binding_id;
  stmt.node = std::move(assign);
  return stmt;
}

inline TStmt make_return_stmt(TExprPtr value, Span span) {
  TStmt stmt;
  stmt.span = span;
  stmt.node = TStmt::Return{std::move(value)};
  return stmt;
}

inline TStmt make_if_stmt(TExprPtr cond,
                   TBlock then_body,
                   std::optional<TBlock> else_body,
                   Span span) {
  TStmt stmt;
  stmt.span = span;
  TStmt::If if_stmt;
  if_stmt.cond = std::move(cond);
  if_stmt.then_body = std::move(then_body);
  if_stmt.else_body = std::move(else_body);
  stmt.node = std::move(if_stmt);
  return stmt;
}

inline TStmt make_break_stmt(Span span) {
  TStmt stmt;
  stmt.span = span;
  stmt.node = TStmt::Break{};
  return stmt;
}

inline void append_stmt_vector(std::vector<TStmt>& dst, std::vector<TStmt>&& src) {
  for (auto& stmt : src) dst.push_back(std::move(stmt));
}

} // namespace nebula::frontend
