#pragma once

#include "frontend/target_intrinsics.hpp"
#include "nir/ir.hpp"

#include <algorithm>
#include <sstream>
#include <string>
#include <string_view>

namespace nebula::codegen::freestanding {

using frontend::TargetIntrinsic;
using frontend::Ty;
using nir::Expr;
using nir::Stmt;

inline std::string cpp_type(const Ty &type) {
  switch (type.kind) {
  case Ty::Kind::Int:
    return "__nebula_i64";
  case Ty::Kind::Bool:
    return "bool";
  case Ty::Kind::Void:
    return "void";
  default:
    return {};
  }
}

inline std::string type_name(const Ty &type) {
  switch (type.kind) {
  case Ty::Kind::Int:
    return "Int";
  case Ty::Kind::Float:
    return "Float";
  case Ty::Kind::Bool:
    return "Bool";
  case Ty::Kind::String:
    return "String";
  case Ty::Kind::Void:
    return "Void";
  case Ty::Kind::Struct:
    return "struct " + type.name;
  case Ty::Kind::Enum:
    return "enum " + type.name;
  case Ty::Kind::TypeParam:
    return "type parameter " + type.name;
  case Ty::Kind::Callable:
    return "callable";
  case Ty::Kind::Unknown:
    return "unknown";
  }
  return "unknown";
}

inline bool is_scalar_value_type(const Ty &type) {
  return type.kind == Ty::Kind::Int || type.kind == Ty::Kind::Bool;
}

inline bool is_supported_return_type(const Ty &type) {
  return is_scalar_value_type(type) || type.kind == Ty::Kind::Void;
}

inline std::size_t annotation_count(const std::vector<std::string> &annotations,
                                    std::string_view expected) {
  return static_cast<std::size_t>(std::count(annotations.begin(), annotations.end(), expected));
}

// Unsafe is an effect boundary, not a general escape from the NIR allowlist.
inline const Expr *privileged_expression(const Stmt &statement) {
  const auto *write = std::get_if<Stmt::ExprStmt>(&statement.node);
  const auto *read = std::get_if<Stmt::AssignVar>(&statement.node);
  const Expr *expr = write ? write->expr.get() : read ? read->value.get() : nullptr;
  if (expr == nullptr)
    return nullptr;
  const auto *call = std::get_if<Expr::Call>(&expr->node);
  if (call == nullptr || !call->resolved_callee)
    return nullptr;
  const auto op = frontend::target_intrinsic(*call->resolved_callee);
  if (write)
    return op == TargetIntrinsic::Out8 || op == TargetIntrinsic::Halt ? expr : nullptr;
  return op == TargetIntrinsic::In8 ? expr : nullptr;
}

inline std::string_view invalid_operands(TargetIntrinsic op, const Expr &expression,
                                         const Expr::Call &call) {
  const std::size_t arity = op == TargetIntrinsic::Halt ? 0 : op == TargetIntrinsic::In8 ? 1 : 2;
  if (!call.resolved_callee || call.args.size() != arity || call.args_ref.size() != arity ||
      call.callee_var != 0 || call.host_callback || call.callee != call.resolved_callee->local_name)
    return "inconsistent target call";
  if (op == TargetIntrinsic::Halt)
    return expression.ty.kind == Ty::Kind::Void ? "" : "incorrect halt signature";
  const auto result = op == TargetIntrinsic::Out8 ? Ty::Kind::Void : Ty::Kind::Int;
  const auto first = op == TargetIntrinsic::LiteralByteAt ? Ty::Kind::String : Ty::Kind::Int;
  if (expression.ty.kind != result || !call.args[0] || call.args[0]->ty.kind != first ||
      (arity == 2 && (!call.args[1] || call.args[1]->ty.kind != Ty::Kind::Int)))
    return "incorrect intrinsic signature";
  return frontend::intrinsic_operand_error(op, *call.args[0],
                                           arity == 2 ? call.args[1].get() : nullptr);
}

// Only fixed instruction templates reach the assembler. The byte and index
// expressions are evaluated once. No source string is interpolated into C++.
inline std::string emit_intrinsic(TargetIntrinsic op, const Expr::Call &call,
                                  const std::string &value) {
  if (op == TargetIntrinsic::Halt)
    return R"([]() { __asm__ __volatile__("cli" ::: "memory", "cc"); )"
           R"(for (;;) __asm__ __volatile__("hlt" ::: "memory"); }())";
  const auto &first = *call.args[0];
  std::ostringstream text;
  if (op == TargetIntrinsic::LiteralByteAt) {
    const auto &bytes = std::get<Expr::StringLit>(first.node).value;
    text << "[](__nebula_i64 i) -> __nebula_i64 { static constexpr unsigned char data[] = {";
    for (const char c : bytes)
      text << static_cast<unsigned>(static_cast<unsigned char>(c)) << ", ";
    text << "0}; if (i < 0 || i > " << bytes.size() << ") __builtin_trap(); "
         << "return i == " << bytes.size() << " ? -1 : data[i]; }(" << value << ")";
    return text.str();
  }

  const auto port = std::get<Expr::IntLit>(first.node).value;
  if (op == TargetIntrinsic::In8) {
    text
      << "[]() -> __nebula_i64 { unsigned char b; "
      << "__asm__ __volatile__(\"inb %w1, %b0\" : \"=a\"(b) : \"Nd\"(static_cast<unsigned short>("
      << port << ")) : \"memory\"); return b; }()";
  } else {
    text << "[](__nebula_i64 b) { if (b < 0 || b > 255) __builtin_trap(); "
         << "__asm__ __volatile__(\"outb %b0, %w1\" : : \"a\"(static_cast<unsigned char>(b)), "
         << "\"Nd\"(static_cast<unsigned short>(" << port << ")) : \"memory\"); }(" << value << ")";
  }
  return text.str();
}

} // namespace nebula::codegen::freestanding
