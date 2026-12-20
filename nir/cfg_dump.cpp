#include "nir/cfg_ir.hpp"

#include <sstream>
#include <string>
#include <type_traits>
#include <variant>

namespace nebula::nir::cfgir {
namespace {

static std::string ty_short(const Ty& t) {
  return frontend::ty_to_string(t);
}

static std::string op_name(const Op& op) {
  return std::visit(
      [&](auto&& n) -> std::string {
        using N = std::decay_t<decltype(n)>;
        if constexpr (std::is_same_v<N, Op::Param>) return "param";
        if constexpr (std::is_same_v<N, Op::ConstInt>) return "const_i64";
        if constexpr (std::is_same_v<N, Op::ConstBool>) return "const_bool";
        if constexpr (std::is_same_v<N, Op::ConstFloat>) return "const_f64";
        if constexpr (std::is_same_v<N, Op::ConstString>) return "const_str";
        if constexpr (std::is_same_v<N, Op::Bin>) return "binop";
        if constexpr (std::is_same_v<N, Op::Unary>) return "unary";
        if constexpr (std::is_same_v<N, Op::Await>) return "await";
        if constexpr (std::is_same_v<N, Op::CmpLt>) return "cmp_lt";
        if constexpr (std::is_same_v<N, Op::Call>) return "call";
        if constexpr (std::is_same_v<N, Op::Closure>) return "closure";
        if constexpr (std::is_same_v<N, Op::LoadField>) return "load_field";
        if constexpr (std::is_same_v<N, Op::EnumIsVariant>) return "enum_is_variant";
        if constexpr (std::is_same_v<N, Op::EnumPayload>) return "enum_payload";
        if constexpr (std::is_same_v<N, Op::StoreField>) return "store_field";
        if constexpr (std::is_same_v<N, Op::Construct>) return "construct";
        if constexpr (std::is_same_v<N, Op::AllocHint>) return "alloc_hint";
        if constexpr (std::is_same_v<N, Op::Undef>) return "undef";
        return "op";
      },
      op.node);
}

static std::string binop_str(BinOp op) {
  switch (op) {
  case BinOp::Add: return "+";
  case BinOp::Sub: return "-";
  case BinOp::Mul: return "*";
  case BinOp::Div: return "/";
  case BinOp::Mod: return "%";
  case BinOp::Eq: return "==";
  case BinOp::Ne: return "!=";
  case BinOp::Lt: return "<";
  case BinOp::Lte: return "<=";
  case BinOp::Gt: return ">";
  case BinOp::Gte: return ">=";
  case BinOp::And: return "&&";
  case BinOp::Or: return "||";
  }
  return "+";
}

} // namespace

std::string dump_cfg_ir(const FunctionCFG& f) {
  std::ostringstream os;
  os << "cfg_ir: fn " << f.name << " entry=bb" << f.entry << "\n";
  for (const auto& bb : f.blocks) {
    os << "  bb" << bb.id << " preds=[";
    for (std::size_t i = 0; i < bb.preds.size(); ++i) {
      if (i) os << ",";
      os << "bb" << bb.preds[i];
    }
    os << "] succs=[";
    for (std::size_t i = 0; i < bb.succs.size(); ++i) {
      if (i) os << ",";
      os << "bb" << bb.succs[i];
    }
    os << "]";
    if (!bb.region_stack.empty()) {
      os << " regions=[";
      for (std::size_t i = 0; i < bb.region_stack.size(); ++i) {
        if (i) os << "/";
        os << bb.region_stack[i];
      }
      os << "]";
    }
    if (!bb.annotation_stack.empty()) {
      os << " ann=[";
      for (std::size_t i = 0; i < bb.annotation_stack.size(); ++i) {
        if (i) os << ",";
        os << "@" << bb.annotation_stack[i];
      }
      os << "]";
    }
    os << "\n";

    for (const auto& p : bb.phis) {
      os << "    %" << p.result;
      if (!p.debug_name.empty()) os << "(" << p.debug_name << ")";
      os << " : " << ty_short(p.ty) << " = phi ";
      for (std::size_t i = 0; i < p.incomings.size(); ++i) {
        const auto& [pred, val] = p.incomings[i];
        if (i) os << ", ";
        os << "[bb" << pred << " -> %" << val << "]";
      }
      os << "\n";
    }

    for (const auto& ins : bb.instrs) {
      os << "    %" << ins.result;
      if (!ins.debug_name.empty()) os << "(" << ins.debug_name << ")";
      os << " : " << ty_short(ins.ty) << " = " << op_name(ins.op) << " ";

      std::visit(
          [&](auto&& n) {
            using N = std::decay_t<decltype(n)>;
            if constexpr (std::is_same_v<N, Op::Param>) {
              os << "v" << n.var << " " << n.name;
            } else if constexpr (std::is_same_v<N, Op::ConstInt>) {
              os << n.value;
            } else if constexpr (std::is_same_v<N, Op::ConstBool>) {
              os << (n.value ? "true" : "false");
            } else if constexpr (std::is_same_v<N, Op::ConstFloat>) {
              os << n.value;
            } else if constexpr (std::is_same_v<N, Op::ConstString>) {
              os << "\"...\"";
            } else if constexpr (std::is_same_v<N, Op::Bin>) {
              os << "%" << n.lhs << " " << binop_str(n.op) << " %" << n.rhs;
            } else if constexpr (std::is_same_v<N, Op::Unary>) {
              os << "!";
              os << "%" << n.value;
            } else if constexpr (std::is_same_v<N, Op::Await>) {
              os << "%" << n.future;
            } else if constexpr (std::is_same_v<N, Op::CmpLt>) {
              os << "%" << n.lhs << " < %" << n.rhs;
            } else if constexpr (std::is_same_v<N, Op::Call> || std::is_same_v<N, Op::Closure> ||
                                 std::is_same_v<N, Op::Construct>) {
              if constexpr (std::is_same_v<N, Op::Construct>) os << n.type_name;
              else os << n.callee;
              os << "(";
              for (std::size_t i = 0; i < n.args.size(); ++i) {
                if (i) os << ", ";
                os << "%" << n.args[i];
              }
              os << ")";
            } else if constexpr (std::is_same_v<N, Op::LoadField>) {
              os << "%" << n.base << "." << n.field;
            } else if constexpr (std::is_same_v<N, Op::EnumIsVariant>) {
              os << "%" << n.subject << " is " << n.variant_name << "#" << n.variant_index;
            } else if constexpr (std::is_same_v<N, Op::EnumPayload>) {
              os << "%" << n.subject << " payload " << n.variant_name << "#" << n.variant_index;
            } else if constexpr (std::is_same_v<N, Op::StoreField>) {
              os << "%" << n.base << "." << n.field << " = %" << n.value;
            } else if constexpr (std::is_same_v<N, Op::AllocHint>) {
              os << "hint ";
              switch (n.kind) {
              case PrefixKind::Shared: os << "shared "; break;
              case PrefixKind::Unique: os << "unique "; break;
              case PrefixKind::Heap: os << "heap "; break;
              case PrefixKind::Promote: os << "promote "; break;
              }
              os << n.type_name << "(";
              for (std::size_t i = 0; i < n.args.size(); ++i) {
                if (i) os << ", ";
                os << "%" << n.args[i];
              }
              os << ")";
            } else if constexpr (std::is_same_v<N, Op::Undef>) {
              os << "";
            }
          },
          ins.op.node);

      os << "\n";
    }

    if (bb.term.has_value()) {
      os << "    term: ";
      std::visit(
          [&](auto&& t) {
            using T = std::decay_t<decltype(t)>;
            if constexpr (std::is_same_v<T, Terminator::Jump>) {
              os << "jmp bb" << t.target;
            } else if constexpr (std::is_same_v<T, Terminator::Branch>) {
              os << "br %" << t.cond << " ? bb" << t.then_bb << " : bb" << t.else_bb;
            } else if constexpr (std::is_same_v<T, Terminator::Ret>) {
              os << "ret";
              if (t.value.has_value()) os << " %" << *t.value;
            }
          },
          bb.term->node);
      os << "\n";
    }
  }
  return os.str();
}

} // namespace nebula::nir::cfgir
