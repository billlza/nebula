#pragma once

#include "codegen/symbol_names.hpp"
#include "nir/ir.hpp"

#include <string>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::codegen::detail {

inline bool is_scoped_literal(const nir::Expr &value) {
  const auto *closure = std::get_if<nir::Expr::Closure>(&value.node);
  return closure && closure->scoped();
}

inline std::string closure_target(const std::string &name, const std::vector<std::string> &types) {
  auto target = "::" + name;
  if (types.empty())
    return target;
  target += "<";
  for (const auto &type : types) {
    if (target.back() != '<')
      target += ", ";
    target += type;
  }
  return target + ">";
}

inline std::string capture_owner(const nir::Param& p) {
  return "__nb_owner_" + std::to_string(p.var);
}

// Hold the owner in the lifted function itself. An async frame takes
// its own strong reference before initial suspension and acquires its
// mutable loan only on first resume. Unwinding releases both.
inline void open_captures(auto& out, const nir::Function& fn) {
  for (const auto& p : fn.params) {
    if (!p.shared_capture) continue;
    const auto guard = "__nb_loan_" + std::to_string(p.var);
    out.line("auto ", guard, " = nebula::rt::borrow_capture(std::move(", capture_owner(p), "));");
    out.line("auto& ", cpp_local_name(p.var, p.name), " = ", guard, ".get();");
  }
}

struct ClosureOperands {
  std::string captures;
  std::string parameters;
  std::string arguments;
};

inline ClosureOperands closure_operands(const frontend::Ty &ty, const nir::Expr::Closure &closure,
                                        const auto &cpp_decl, const auto &forward_owned_value,
                                        const auto &operand) {
  std::string captures, params, args;
  for (std::size_t i = 0; i < ty.callable_params.size(); ++i) {
    const auto name = "__nb_param_" + std::to_string(i);
    const auto &param = ty.callable_params[i];
    const bool ref = ty.callable_params_ref.at(i);
    if (i)
      params += ", ";
    params += cpp_decl(param, name, ref);
    if (!args.empty())
      args += ", ";
    args += ref ? name : forward_owned_value(param, name);
  }
  for (std::size_t i = 0; i < closure.captures.size(); ++i) {
    const auto name = "__nb_capture_" + std::to_string(i);
    if (i)
      captures += ", ";
    const auto mode = closure.mode(i);
    if (is_capture_loan(mode)) captures += "&";
    const auto value = operand(*closure.captures[i]);
    if (!args.empty()) args += ", ";
    captures += name + " = ";
    captures += mode == frontend::CaptureMode::SharedState ? "nebula::rt::make_capture(" + value + ")" : value;
    args += name;
  }
  return {std::move(captures), std::move(params), std::move(args)};
}

} // namespace nebula::codegen::detail
