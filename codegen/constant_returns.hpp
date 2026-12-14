#pragma once

#include "nir/runtime_ops.hpp"

#include <cstddef>
#include <optional>
#include <string>
#include <unordered_map>
#include <variant>
#include <vector>

namespace nebula::codegen::detail {

// Only calls to the resolved std constructors below are pure here. Do not
// infer purity from a local spelling, or follow a chain of user calls.
inline bool constant_json(const nir::Expr& expr) {
  using nir::Expr;
  const auto* call = std::get_if<Expr::Call>(&expr.node);
  if (!call) return false;
  const auto& args = call->args;
  if (args.empty()) return is_direct_std_call(*call, "json", "null_value");
  if (args.size() == 1) {
    const auto& value = args.front()->node;
    return (is_direct_std_call(*call, "json", "string_value") &&
            std::holds_alternative<Expr::StringLit>(value)) ||
           (is_direct_std_call(*call, "json", "int_value") &&
            std::holds_alternative<Expr::IntLit>(value)) ||
           (is_direct_std_call(*call, "json", "bool_value") &&
            std::holds_alternative<Expr::BoolLit>(value));
  }
  if (args.size() > 18 || args.size() % 2 != 0 ||
      !is_direct_std_call(*call, "json", "object" + std::to_string(args.size() / 2))) return false;
  for (std::size_t i = 0; i < args.size(); i += 2) {
    if (!std::holds_alternative<Expr::StringLit>(args[i]->node) ||
        !constant_json(*args[i + 1])) return false;
  }
  return true;
}

// Flatten only resolved std calls, visiting the left operand first. Both
// constant recognition and emission must agree on the leaves of a chain.
class BytesOperands {
  std::vector<const nir::Expr*> pending;

public:
  explicit BytesOperands(const nir::Expr& expr) : pending{&expr} {}

  const nir::Expr* next() {
    while (!pending.empty()) {
      const auto* part = pending.back();
      pending.pop_back();
      const auto* call = std::get_if<nir::Expr::Call>(&part->node);
      if (!call || !is_direct_std_call(*call, "bytes", "concat") || call->args.size() != 2) {
        return part;
      }
      pending.push_back(call->args[1].get());
      pending.push_back(call->args[0].get());
    }
    return nullptr;
  }
};

inline bool constant_bytes(const nir::Expr& expr) {
  BytesOperands parts(expr);
  while (const auto* part = parts.next()) {
    const auto* call = std::get_if<nir::Expr::Call>(&part->node);
    if (!call || !is_direct_std_call(*call, "bytes", "from_string") || call->args.size() != 1 ||
        !std::holds_alternative<nir::Expr::StringLit>(call->args.front()->node)) return false;
  }
  return true;
}

struct ConstantReturn {
  const nir::Expr* expression;
  bool json;
};

inline std::optional<ConstantReturn> constant_return(const nir::Function& fn) {
  if (fn.is_async || fn.is_extern || !fn.params.empty() || !fn.type_params.empty() ||
      !fn.body || fn.body->stmts.size() != 1) return std::nullopt;
  const auto* ret = std::get_if<nir::Stmt::Return>(&fn.body->stmts.front().node);
  const auto& type = fn.ret.qualified_name;
  if (!ret || !ret->value || !type || type->package_name != "std") return std::nullopt;
  if (type->module_name == "json" && type->local_name == "Json" && constant_json(*ret->value)) {
    return ConstantReturn{ret->value.get(), true};
  }
  if (type->module_name == "bytes" && type->local_name == "Bytes" && constant_bytes(*ret->value)) {
    return ConstantReturn{ret->value.get(), false};
  }
  return std::nullopt;
}

struct FunctionSymbol {
  std::string name;
  std::optional<ConstantReturn> constant;
  bool needs_value_entry = false;
  bool is_string_length = false;

  std::string value_name() const { return needs_value_entry ? "__nebula_callback_" + name : name; }
  std::string accessor() const { return name + "_constant"; }

  // JSON constants share their successful parse result with ordinary reads.
  std::string read_constant() const {
    const auto access = accessor() + "()";
    return constant->json ? "nebula::rt::result_ok_ref(" + access + ")" : access;
  }
};
using FunctionSymbolMap = std::unordered_map<std::string, FunctionSymbol>;

inline const FunctionSymbol* constant_callee(const FunctionSymbolMap& symbols,
                                           const nir::Expr::Call& call) {
  if (call.kind != nir::CallKind::Direct || !call.resolved_callee || !call.args.empty()) {
    return nullptr;
  }
  const auto it = symbols.find(nir::call_target_identity(call));
  return it != symbols.end() && it->second.constant ? &it->second : nullptr;
}

} // namespace nebula::codegen::detail
