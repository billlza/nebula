#pragma once

#include "frontend/typed_builders.hpp"

#include <algorithm>
#include <cstddef>
#include <memory>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nebula::frontend {

inline bool is_c_abi_safe_scalar_ty(const Ty &ty) {
  return ty.kind == Ty::Kind::Int || ty.kind == Ty::Kind::Float || ty.kind == Ty::Kind::Bool;
}

namespace host_interface {

// '$' cannot occur in source identifiers. The private record and variant
// are recognized by the backend when constructing a host adapter.
inline constexpr std::string_view receiver_suffix = "$host";
inline constexpr std::string_view callback_prefix = "call_";
inline constexpr char variant[] = "Host";

inline std::string field_name(const std::string &method) {
  return std::string(callback_prefix) + method;
}

enum class Protocol { Invalid, Scalar, Utf8 };

inline Protocol protocol(const std::vector<std::string> &tags, std::string_view marker) {
  if (tags.size() == 1 && tags.front() == marker)
    return Protocol::Scalar;
  if (tags.size() == 2 && ((tags[0] == marker && tags[1] == "host_utf8") ||
                           (tags[1] == marker && tags[0] == "host_utf8")))
    return Protocol::Utf8;
  return Protocol::Invalid;
}

// Check the entire declaration, including unused methods. Text is an opt-in
// for each boundary and never changes the ordinary @abi_c scalar set.
inline bool valid_tail(const TFunctionSig &sig, Protocol mode) {
  const auto allowed = [mode](const Ty &ty) {
    return is_c_abi_safe_scalar_ty(ty) || (mode == Protocol::Utf8 && ty.kind == Ty::Kind::String);
  };
  return mode != Protocol::Invalid && !sig.params.empty() && !sig.is_async &&
         !sig.is_unsafe_callable &&
         std::ranges::find(sig.params_ref, true) == sig.params_ref.end() &&
         !sig.borrows.returns_loan() && sig.borrows.bounded.empty() &&
         std::all_of(sig.params.begin() + 1, sig.params.end(), allowed) &&
         (sig.ret.kind == Ty::Kind::Void || allowed(sig.ret));
}

inline Ty receiver(const Ty &erased) {
  auto name = erased.qualified_name.value();
  name.local_name += receiver_suffix;
  return Ty::Struct(name.local_name, {}, name);
}

inline Ty callback(const TFunctionSig &sig) {
  return Ty::Callable({sig.params.begin() + 1, sig.params.end()}, sig.ret);
}

inline TStruct record(const Ty &type, Span span, const auto &requirements) {
  TStruct result;
  result.span = span;
  result.name = type.name;
  result.qualified_name = *type.qualified_name;
  for (const auto &[name, req] : requirements)
    result.fields.push_back({req.span, field_name(name), callback(req.signature)});
  return result;
}

// Model the indirect call in the typed program. No pointer, native object
// or user-spellable handle enters Nebula's source-level type system.
inline TFunction adapter(const Ty &type, const std::string &method, Span span,
                         const TFunctionSig &sig) {
  TFunction fn;
  fn.span = span;
  fn.name = type.name + "." + method;
  fn.qualified_name = *type.qualified_name;
  fn.qualified_name.local_name = fn.name;
  fn.ret = sig.ret;
  auto &body = fn.body.emplace();
  body.span = span;
  LocalBindingId next = 1;
  fn.params.push_back({span, false, "receiver", type, next++});
  auto field = std::make_unique<TExpr>();
  field->span = span;
  field->ty = callback(sig);
  field->node = TExpr::FieldRef{"receiver", field_name(method), fn.params.front().binding_id};
  TExpr::Call call;
  call.callee = "invoke";
  call.kind = TExpr::CallKind::Indirect;
  call.host_callback = true;
  call.callee_binding_id = next++;
  body.stmts.push_back(
    make_let_stmt(call.callee, callback(sig), std::move(field), span, call.callee_binding_id));
  for (std::size_t i = 1; i < sig.params.size(); ++i) {
    const auto name = "argument" + std::to_string(i);
    fn.params.push_back({span, false, name, sig.params[i], next++});
    call.args.push_back(make_var_ref_expr(name, sig.params[i], span, fn.params.back().binding_id));
    call.args_ref.push_back(false);
  }
  auto value = std::make_unique<TExpr>();
  value->span = span;
  value->ty = sig.ret;
  value->node = std::move(call);
  if (fn.ret.kind == Ty::Kind::Void) {
    auto &stmt = body.stmts.emplace_back();
    stmt.span = span;
    stmt.node = TStmt::ExprStmt{std::move(value)};
  } else {
    body.stmts.push_back(make_return_stmt(std::move(value), span));
  }
  return fn;
}

} // namespace host_interface
} // namespace nebula::frontend
