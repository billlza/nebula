#pragma once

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
    if (closure.mode(i) != frontend::CaptureMode::Snapshot)
      captures += "&";
    captures += name + " = " + operand(*closure.captures[i]);
    if (!args.empty())
      args += ", ";
    args += name;
  }
  return {std::move(captures), std::move(params), std::move(args)};
}

} // namespace nebula::codegen::detail
