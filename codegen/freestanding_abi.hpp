#pragma once

#include "boot/freestanding_abi.hpp"
#include "codegen/freestanding_primitives.hpp"
#include "codegen/symbol_names.hpp"

#include <map>
#include <sstream>
#include <string>
#include <string_view>

namespace nebula::codegen::freestanding {

using Exports = std::map<std::string, const nir::Function *>;

inline bool is_export(const nir::Function &function) {
  return annotation_count(function.annotations, "export") ||
         annotation_count(function.annotations, "abi_c");
}

// Only register scalars cross this ABI. The local name and signature are
// both on the wire. Neither the generated internal name nor module paths are.
inline std::string_view collect_export(const nir::Function &fn, Exports &exports) {
  if (annotation_count(fn.annotations, "export") != 1 ||
      annotation_count(fn.annotations, "abi_c") != 1 || fn.annotations.size() != 2)
    return "expected exactly @export and @abi_c on a non-entry function";
  if (exports.size() >= boot::kMaxScalarExports)
    return "too many freestanding exports";
  if (!boot::scalar_export_name(fn.name))
    return "expected an ASCII identifier of at most 96 bytes";
  if (fn.params.size() > boot::kMaxRegisterArguments)
    return "the scalar ABI has six integer argument registers";
  if (!is_supported_return_type(fn.ret))
    return "expected an Int, Bool or Void return";
  for (const auto &item : exports)
    if (item.second->name == fn.name)
      return "two root definitions have the same freestanding export name";
  const auto code = [](const Ty &ty) {
    return ty.kind == Ty::Kind::Int ? 'i' : ty.kind == Ty::Kind::Bool ? 'b' : 'v';
  };
  std::string symbol(boot::kScalarPrefix);
  symbol += code(fn.ret);
  symbol += '_';
  if (fn.params.empty())
    symbol += 'n';
  for (const auto &parameter : fn.params) {
    if (parameter.is_ref || !is_scalar_value_type(parameter.ty))
      return "expected Int or Bool arguments passed by value";
    symbol += code(parameter.ty);
  }
  symbol += "_" + fn.name;
  if (!boot::scalar_export_symbol(symbol) || !exports.emplace(symbol, &fn).second)
    return "invalid or duplicate freestanding symbol";
  return {};
}

inline std::string export_wrapper(const std::string &symbol, const nir::Function &fn) {
  std::ostringstream signature, args;
  signature << "extern \"C\" __attribute__((used, visibility(\"default\"))) " << cpp_type(fn.ret)
            << " " << symbol << "(";
  for (std::size_t i = 0; i < fn.params.size(); ++i) {
    if (i) {
      signature << ", ";
      args << ", ";
    }
    signature << cpp_type(fn.params[i].ty) << " a" << i;
    args << "a" << i;
  }
  signature << ") { return " << emitted_cpp_function_name(fn) << "(" << args.str() << "); }";
  return signature.str();
}

} // namespace nebula::codegen::freestanding
