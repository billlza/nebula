#pragma once

#include "nir/ir.hpp"

#include <string>

namespace nebula::codegen {

inline std::string op_to_cpp(nebula::nir::BinOp op) {
  switch (op) {
  case nebula::nir::BinOp::Add: return "+";
  case nebula::nir::BinOp::Sub: return "-";
  case nebula::nir::BinOp::Mul: return "*";
  case nebula::nir::BinOp::Div: return "/";
  case nebula::nir::BinOp::Mod: return "%";
  case nebula::nir::BinOp::Eq: return "==";
  case nebula::nir::BinOp::Ne: return "!=";
  case nebula::nir::BinOp::Lt: return "<";
  case nebula::nir::BinOp::Lte: return "<=";
  case nebula::nir::BinOp::Gt: return ">";
  case nebula::nir::BinOp::Gte: return ">=";
  case nebula::nir::BinOp::And: return "&&";
  case nebula::nir::BinOp::Or: return "||";
  }
  return "+";
}

} // namespace nebula::codegen
