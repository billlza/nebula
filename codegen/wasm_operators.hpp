#pragma once

#include "codegen/wasm_binary.hpp"
#include "nir/ir.hpp"

namespace nebula::codegen::wasm {

// Both operands are already on the stack. Reuse three i64 locals after
// evaluating the children, so nested expressions never clobber a parent.
inline void checked_integer(Writer &out, nir::BinOp op, std::size_t scratch) {
  using B = nir::BinOp;
  const auto a = scratch, b = a + 1, result = b + 1;
  const auto get = [&](std::size_t index) { out.indexed(Op::Get, index); };
  out.indexed(Op::Set, b);
  out.indexed(Op::Set, a);
  if (op == B::Mod) {
    // rem_s otherwise returns zero for MIN % -1, unlike the checked ABI.
    get(a);
    out.integer(std::numeric_limits<std::int64_t>::min());
    out.op(Op::I64Eq);
    get(b);
    out.integer(-1);
    out.op(Op::I64Eq);
    out.op(Op::And);
    out.trap_if();
    get(a);
    get(b);
    out.op(Op::Rem);
    return;
  }
  get(a);
  get(b);
  switch (op) {
  case B::Add:
    out.op(Op::Add);
    break;
  case B::Sub:
    out.op(Op::Sub);
    break;
  case B::Mul:
    out.op(Op::Mul);
    break;
  default:
    throw Rejection{{}, "unsupported checked integer operation"};
  }
  out.indexed(Op::Set, result);
  if (op == B::Mul) {
    // A nonzero factor must divide the product back to its partner.
    // Signed division itself traps on MIN / -1.
    get(a);
    out.op(Op::I64Eqz);
    out.op(Op::Eqz);
    out.begin(Op::If);
    get(result);
    get(a);
    out.op(Op::Div);
    get(b);
    out.op(Op::I64Ne);
    out.trap_if();
    out.op(Op::End);
  } else {
    // Overflow iff the sign of the result differs from a and the sign
    // of b differs from the result (add) or from a (subtract).
    get(a);
    get(result);
    out.op(Op::I64Xor);
    get(b);
    get(op == B::Add ? result : a);
    out.op(Op::I64Xor);
    out.op(Op::I64And);
    out.integer(0);
    out.op(Op::I64Lt);
    out.trap_if();
  }
  get(result);
}

inline Op scalar_op(nir::BinOp op, Type input, const frontend::Span &span) {
  using B = nir::BinOp;
  if (input == Type::I32) {
    if (op == B::Eq)
      return Op::Eq;
    if (op == B::Ne)
      return Op::Ne;
  }
  if (input == Type::I64 || input == Type::F64) {
    const bool fp = input == Type::F64;
    switch (op) {
    case B::Eq:
      return fp ? Op::F64Eq : Op::I64Eq;
    case B::Ne:
      return fp ? Op::F64Ne : Op::I64Ne;
    case B::Lt:
      return fp ? Op::F64Lt : Op::I64Lt;
    case B::Lte:
      return fp ? Op::F64Le : Op::I64Le;
    case B::Gt:
      return fp ? Op::F64Gt : Op::I64Gt;
    case B::Gte:
      return fp ? Op::F64Ge : Op::I64Ge;
    case B::Div:
      return fp ? Op::F64Div : Op::Div;
    default:
      break;
    }
    if (fp) {
      if (op == B::Add)
        return Op::F64Add;
      if (op == B::Sub)
        return Op::F64Sub;
      if (op == B::Mul)
        return Op::F64Mul;
    }
  }
  throw Rejection{span, "unsupported scalar operation"};
}

} // namespace nebula::codegen::wasm
