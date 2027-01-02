#pragma once

#include "frontend/target_intrinsics.hpp"
#include "nir/ir.hpp"

#include <algorithm>
#include <set>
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

// Calls may perform I/O or modify a mapped page. Checked arithmetic may
// trap. C++ does not sequence ordinary arguments or comparison operands
// left to right, so give competing evaluations their own full expressions.
inline bool may_have_effects(const Expr &value) {
  return !std::holds_alternative<Expr::VarRef>(value.node) &&
         !std::holds_alternative<Expr::IntLit>(value.node) &&
         !std::holds_alternative<Expr::BoolLit>(value.node);
}

class ScalarOperands {
public:
  explicit ScalarOperands(bool sequence) : sequence_(sequence) {}

  std::string bind(std::string body) {
    if (!sequence_)
      return body;
    auto name = "__nebula_operand_" + std::to_string(count_++);
    declarations_ += "const auto " + name + " = " + body + "; ";
    return name;
  }

  std::string finish(std::string body) const {
    if (!sequence_)
      return body;
    return "([&]() { " + declarations_ + "return " + body + "; }())";
  }

private:
  bool sequence_;
  std::size_t count_ = 0;
  std::string declarations_;
};

template <class Emit>
std::string direct_call(const std::string &name, const Expr::Call &call, Emit emit) {
  const auto effects = std::count_if(call.args.begin(), call.args.end(),
                                     [](const auto &arg) { return may_have_effects(*arg); });
  ScalarOperands operands(effects > 1);
  std::ostringstream text;
  text << name << "(";
  for (std::size_t index = 0; index < call.args.size(); ++index) {
    if (index != 0)
      text << ", ";
    text << operands.bind(emit(*call.args[index]));
  }
  text << ")";
  return operands.finish(text.str());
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
    return op == TargetIntrinsic::Out8 || op == TargetIntrinsic::Halt ||
               op == TargetIntrinsic::Store64
             ? expr
             : nullptr;
  return op == TargetIntrinsic::In8 || op == TargetIntrinsic::Load64 ||
             op == TargetIntrinsic::Syscall
           ? expr
           : nullptr;
}

inline std::string_view invalid_operands(TargetIntrinsic op, const Expr &expression,
                                         const Expr::Call &call) {
  const bool unary = op == TargetIntrinsic::In8 || op == TargetIntrinsic::Load64;
  const std::size_t arity = op == TargetIntrinsic::Halt ? 0 : unary ? 1 : 2;
  if (!call.resolved_callee || call.args.size() != arity || call.args_ref.size() != arity ||
      call.callee_var != 0 || call.host_callback || call.callee != call.resolved_callee->local_name)
    return "inconsistent target call";
  if (op == TargetIntrinsic::Halt)
    return expression.ty.kind == Ty::Kind::Void ? "" : "incorrect halt signature";
  const auto result =
    op == TargetIntrinsic::Out8 || op == TargetIntrinsic::Store64 ? Ty::Kind::Void : Ty::Kind::Int;
  const auto first = op == TargetIntrinsic::LiteralByteAt ? Ty::Kind::String : Ty::Kind::Int;
  if (expression.ty.kind != result || !call.args[0] || call.args[0]->ty.kind != first ||
      (arity == 2 && (!call.args[1] || call.args[1]->ty.kind != Ty::Kind::Int)))
    return "incorrect intrinsic signature";
  return frontend::intrinsic_operand_error(op, *call.args[0],
                                           arity == 2 ? call.args[1].get() : nullptr);
}

// Only fixed instruction templates reach the assembler. The byte and index
// expressions are evaluated once. No source string is interpolated into C++.
template <class Emit>
std::string emit_intrinsic(TargetIntrinsic op, const Expr::Call &call, Emit emit) {
  if (op == TargetIntrinsic::Halt)
    return R"([]() { __asm__ __volatile__("cli" ::: "memory", "cc"); )"
           R"(for (;;) __asm__ __volatile__("hlt" ::: "memory"); }())";
  const auto &first = *call.args[0];
  std::ostringstream text;
  if (op == TargetIntrinsic::Load64 || op == TargetIntrinsic::Store64) {
    // No C++ pointer/lifetime assumptions about a physical or user mapping.
    // Sequence the address, alignment check and value exactly once.
    text << "[&]() { const __nebula_i64 a = " << emit(first)
         << "; if (a % 8 != 0) __builtin_trap(); ";
    if (op == TargetIntrinsic::Load64)
      text
        << R"cpp(__nebula_i64 v; __asm__ __volatile__("movq (%1), %0" : "=r"(v) : "r"(a) : "memory"); return v; )cpp";
    else
      text << "const __nebula_i64 v = " << emit(*call.args[1])
           << R"cpp(; __asm__ __volatile__("movq %1, (%0)" : : "r"(a), "r"(v) : "memory"); )cpp";
    return text.str() + "}()";
  }
  const std::string value = call.args.size() == 2 ? emit(*call.args[1]) : "";
  if (op == TargetIntrinsic::Syscall) {
    text
      << "[](__nebula_i64 arg) -> __nebula_i64 { __nebula_i64 n = "
      << std::get<Expr::IntLit>(first.node).value << "; "
      << R"cpp(__asm__ __volatile__("int $0x80" : "+a"(n) : "D"(arg) : "memory", "cc"); return n; }()cpp"
      << value << ")";
    return text.str();
  }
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

inline void emit_checked_arithmetic(const std::set<nir::BinOp> &operations, std::ostream &out) {
  using nir::BinOp;
  const auto checked = [&](BinOp op, const std::string &name) {
    if (!operations.contains(op))
      return;
    out << "static __nebula_i64 __nebula_checked_" << name
        << "(__nebula_i64 lhs, __nebula_i64 rhs) {\n"
           "  __nebula_i64 result = 0;\n"
           "  if (__builtin_"
        << name
        << "_overflow(lhs, rhs, &result)) __builtin_trap();\n"
           "  return result;\n}\n\n";
  };
  checked(BinOp::Add, "add");
  checked(BinOp::Sub, "sub");
  checked(BinOp::Mul, "mul");
  if (operations.contains(BinOp::Div) || operations.contains(BinOp::Mod))
    out << "static constexpr __nebula_i64 __nebula_i64_min = "
           "static_cast<__nebula_i64>(-9223372036854775807LL - 1LL);\n\n";
  const auto division = [&](BinOp op, const char *name, char token) {
    if (!operations.contains(op))
      return;
    out << "static __nebula_i64 __nebula_checked_" << name
        << "(__nebula_i64 lhs, __nebula_i64 rhs) {\n"
           "  if (rhs == 0 || (lhs == __nebula_i64_min && rhs == -1)) __builtin_trap();\n"
           "  return lhs "
        << token << " rhs;\n}\n\n";
  };
  division(BinOp::Div, "div", '/');
  division(BinOp::Mod, "mod", '%');
}

} // namespace nebula::codegen::freestanding
