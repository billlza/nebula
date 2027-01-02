#pragma once

#include "frontend/typed_ast.hpp"

#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nebula::frontend {

// The synthetic package cannot be spelled by a source module. A same-named
// local, dependency or FFI function never grants access to an instruction.
enum class TargetIntrinsic { In8, Out8, Halt, LiteralByteAt, Load64, Store64, Syscall };

inline std::optional<TargetIntrinsic> target_intrinsic(const QualifiedName &name) {
  if (name.package_name != "@intrinsic" || name.module_name != "x86_64")
    return std::nullopt;
  if (name.local_name == "x86_in8")
    return TargetIntrinsic::In8;
  if (name.local_name == "x86_out8")
    return TargetIntrinsic::Out8;
  if (name.local_name == "x86_halt")
    return TargetIntrinsic::Halt;
  if (name.local_name == "literal_byte_at")
    return TargetIntrinsic::LiteralByteAt;
  if (name.local_name == "x86_load64")
    return TargetIntrinsic::Load64;
  if (name.local_name == "x86_store64")
    return TargetIntrinsic::Store64;
  if (name.local_name == "uos_syscall")
    return TargetIntrinsic::Syscall;
  return std::nullopt;
}

inline constexpr std::size_t kMaxFreestandingLiteralBytes = 4096;

// Validate the same operand rules before and after NIR lowering. The type
// checker and backend remain responsible for arity and scalar type checks.
template <class Expression>
std::string_view intrinsic_operand_error(TargetIntrinsic op, const Expression &first,
                                         const Expression *second) {
  using Integer = typename Expression::IntLit;
  if (op == TargetIntrinsic::LiteralByteAt) {
    const auto *literal = std::get_if<typename Expression::StringLit>(&first.node);
    if (!literal || literal->value.size() > kMaxFreestandingLiteralBytes)
      return "literal_byte_at requires a string literal of at most 4096 bytes";
    if (second) {
      const auto *index = std::get_if<Integer>(&second->node);
      if (index &&
          (index->value < 0 || static_cast<std::uint64_t>(index->value) > literal->value.size()))
        return "literal_byte_at index exceeds the end of the literal";
    }
    return {};
  }
  const auto *number = std::get_if<Integer>(&first.node);
  if (op == TargetIntrinsic::Load64 || op == TargetIntrinsic::Store64) {
    if (number && number->value % 8 != 0)
      return "x86 word access requires an 8-byte aligned address";
    return {};
  }
  if (op == TargetIntrinsic::Syscall) {
    if (!number || number->value < 0 || number->value > 65535)
      return "uos_syscall requires a service number literal in 0..65535";
    return {};
  }
  if (!number || number->value < 0 || number->value > 65535)
    return "x86 port must be an integer literal in 0..65535";
  if (second) {
    const auto *byte = std::get_if<Integer>(&second->node);
    if (byte && (byte->value < 0 || byte->value > 255))
      return "x86_out8 byte must be in 0..255";
  }
  return {};
}

template <class Register> void install_language_builtins(bool freestanding_x86_64, Register add) {
  const auto declare = [&](std::string name, std::vector<Ty> params, Ty ret, bool target = false,
                           bool privileged = false) {
    TFunctionSig sig;
    sig.name = name;
    sig.qualified_name.local_name = name;
    if (target) {
      sig.qualified_name.package_name = "@intrinsic";
      sig.qualified_name.module_name = "x86_64";
    }
    sig.params = std::move(params);
    sig.params_ref.assign(sig.params.size(), false);
    sig.ret = std::move(ret);
    sig.is_unsafe_callable = privileged;
    add(std::move(name), std::move(sig));
  };
  declare("expect_eq", {Ty::Int(), Ty::Int()}, Ty::Void());
  declare("print", {Ty::String()}, Ty::Void());
  declare("panic", {Ty::String()}, Ty::Void());
  declare("assert", {Ty::Bool(), Ty::String()}, Ty::Void());
  declare("argc", {}, Ty::Int());
  declare("argv", {Ty::Int()}, Ty::String());
  if (freestanding_x86_64) {
    declare("x86_in8", {Ty::Int()}, Ty::Int(), true, true);
    declare("x86_out8", {Ty::Int(), Ty::Int()}, Ty::Void(), true, true);
    declare("x86_halt", {}, Ty::Void(), true, true);
    declare("literal_byte_at", {Ty::String(), Ty::Int()}, Ty::Int(), true);
    declare("x86_load64", {Ty::Int()}, Ty::Int(), true, true);
    declare("x86_store64", {Ty::Int(), Ty::Int()}, Ty::Void(), true, true);
    declare("uos_syscall", {Ty::Int(), Ty::Int()}, Ty::Int(), true, true);
  }
}

} // namespace nebula::frontend
