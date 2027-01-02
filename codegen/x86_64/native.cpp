#include "codegen/x86_64/native.hpp"

#include "boot/protocol_abi_contract.hpp"
#include "boot/freestanding_abi.hpp"
#include "codegen/x86_64/object.hpp"
#include "frontend/target_intrinsics.hpp"

#include <algorithm>
#include <unordered_map>

namespace nebula::codegen::x86_64 {
namespace {
using frontend::TargetIntrinsic;
using nir::BinOp;
using nir::Expr;
using nir::Stmt;
using Slot = std::uint32_t;

static_assert(arguments.size() == boot::kMaxRegisterArguments);
constexpr std::size_t stack_limit = 4096;

struct Function {
  std::size_t start = 0;
  std::size_t frame = 0;
  std::vector<std::pair<std::size_t, Function *>> calls;
  bool visiting = false;
  std::size_t peak = 0;

  // Count saved frame pointers and return addresses. Bound the traversal
  // itself before following the next edge, even on a long acyclic graph.
  std::size_t stack(std::size_t depth) {
    if (depth >= stack_limit / 16 || visiting)
      throw Rejection{"recursive or excessive native call depth"};
    if (peak)
      return peak;
    visiting = true;
    std::size_t child = 0;
    for (const auto &call : calls)
      child = std::max(child, call.second->stack(depth + 1));
    visiting = false;
    peak = frame + 16 + child;
    if (peak > stack_limit)
      throw Rejection{"native call chain exceeds 4096 bytes"};
    return peak;
  }
};

using Functions =
  std::unordered_map<frontend::QualifiedName, Function, frontend::QualifiedNameHash>;

class Body {
  Object &object_;
  Code &code_;
  Functions &targets_;
  Function &fn_;
  std::unordered_map<nir::VarId, Slot> locals_;
  Slot next_ = 0;
  Slot high_ = 0;

  struct Loop {
    std::vector<std::size_t> breaks;
    std::vector<std::size_t> continues;
  };

  Slot reserve() {
    if (next_ >= stack_limit / 8)
      throw Rejection{"excessive native frame"};
    high_ = std::max(high_, next_ + 1);
    return next_++;
  }

  Slot declare(nir::VarId var) {
    const auto slot = reserve();
    if (!locals_.emplace(var, slot).second)
      throw Rejection{"duplicate native binding"};
    return slot;
  }

  Slot local(nir::VarId var) const {
    const auto it = locals_.find(var);
    if (it == locals_.end())
      throw Rejection{"unknown native binding"};
    return it->second;
  }

  void binary(const Expr::Binary &part, unsigned depth) {
    expression(*part.lhs, depth);
    if (part.op == BinOp::And || part.op == BinOp::Or) {
      code_.test();
      const auto skip = code_.jump_if(part.op == BinOp::And ? Cond::equal : Cond::different);
      expression(*part.rhs, depth);
      code_.link(skip, code_.here());
      return;
    }
    const auto lhs = reserve();
    code_.save(lhs);
    expression(*part.rhs, depth);
    code_.emit({0x48, 0x89, 0xc1}); // mov rcx, rax
    code_.load(lhs);
    code_.binary(part.op);
    next_ = lhs;
  }

  void intrinsic(TargetIntrinsic op, const Expr::Call &call, unsigned depth) {
    if (op == TargetIntrinsic::Halt) {
      code_.emit({0xfa, 0xf4, 0xeb, 0xfd}); // cli, then a halt loop
      return;
    }
    if (op == TargetIntrinsic::Load64 || op == TargetIntrinsic::Store64) {
      expression(*call.args[0], depth);
      code_.emit({0xa8, 7}); // test al, 7 before evaluating the store value
      code_.trap_if(Cond::different);
      if (op == TargetIntrinsic::Load64) {
        code_.emit({0x48, 0x8b, 0x00}); // mov rax, [rax]
      } else {
        const auto address = reserve();
        code_.save(address);
        expression(*call.args[1], depth);
        code_.load(address, Reg::cx);
        code_.emit({0x48, 0x89, 0x01}); // mov [rcx], rax
        next_ = address;
      }
      return;
    }
    if (op == TargetIntrinsic::Syscall) {
      expression(*call.args[1], depth);
      code_.emit({0x48, 0x89, 0xc7}); // argument in rdi
      code_.constant(std::get<Expr::IntLit>(call.args[0]->node).value);
      code_.emit({0xcd, 0x80}); // UniverseOS service gate, result in rax
      return;
    }
    if (op == TargetIntrinsic::LiteralByteAt) {
      const auto &bytes = std::get<Expr::StringLit>(call.args[0]->node).value;
      expression(*call.args[1], depth);
      code_.emit({0x48, 0x3d}); // cmp rax, length (unsigned excludes negatives)
      code_.word(static_cast<std::uint32_t>(bytes.size()));
      code_.trap_if(Cond::above);
      const auto read = code_.jump_if(Cond::different);
      code_.constant(-1);
      const auto end = code_.jump();
      code_.link(read, code_.here());
      object_.literal_address(bytes);
      code_.emit({0x0f, 0xb6, 0x04, 0x01}); // movzx eax, byte [rcx + rax]
      code_.link(end, code_.here());
      return;
    }
    if (op == TargetIntrinsic::Out8) {
      expression(*call.args[1], depth);
      code_.emit({0x48, 0x3d});
      code_.word(255);
      code_.trap_if(Cond::above);
    } else if (op != TargetIntrinsic::In8) {
      throw Rejection{"unknown native intrinsic"};
    }
    const auto port = std::get<Expr::IntLit>(call.args[0]->node).value;
    code_.emit({0xba}); // mov edx, port
    code_.word(static_cast<std::uint32_t>(port));
    if (op == TargetIntrinsic::In8)
      code_.emit({0x31, 0xc0, 0xec}); // xor eax, eax; in al, dx
    else
      code_.emit({0xee}); // out dx, al
  }

  void call(const Expr::Call &part, unsigned depth) {
    if (!part.resolved_callee)
      throw Rejection{"unresolved native call"};
    if (const auto op = frontend::target_intrinsic(*part.resolved_callee))
      return intrinsic(*op, part, depth);
    const auto target = targets_.find(*part.resolved_callee);
    if (target == targets_.end() || part.args.size() > arguments.size())
      throw Rejection{"expected a direct call with at most six register arguments"};
    // Evaluate once in source order. Nested calls cannot clobber earlier arguments.
    const Slot base = next_;
    for (const auto &arg : part.args) {
      expression(*arg, depth);
      code_.save(reserve());
    }
    for (std::size_t i = 0; i < part.args.size(); ++i)
      code_.load(base + static_cast<Slot>(i), arguments[i]);
    next_ = base;
    code_.emit({0xe8});
    fn_.calls.emplace_back(code_.word(), &target->second);
  }

  void expression(const Expr &expr, unsigned depth = 0) {
    if (depth >= 256)
      throw Rejection{"native expression nesting limit exceeded"};
    if (const auto *n = std::get_if<Expr::IntLit>(&expr.node))
      code_.constant(n->value);
    else if (const auto *n = std::get_if<Expr::BoolLit>(&expr.node))
      code_.constant(n->value ? 1 : 0);
    else if (const auto *n = std::get_if<Expr::VarRef>(&expr.node))
      code_.load(local(n->var));
    else if (const auto *n = std::get_if<Expr::Call>(&expr.node))
      call(*n, depth + 1);
    else if (const auto *n = std::get_if<Expr::Binary>(&expr.node))
      binary(*n, depth + 1);
    else if (const auto *n = std::get_if<Expr::Unary>(&expr.node)) {
      expression(*n->inner, depth + 1);
      code_.test();
      code_.boolean(Cond::equal);
    } else {
      throw Rejection{"unsupported native expression"};
    }
  }

  void loop(const nir::Block &body, unsigned depth, const auto &condition, const auto &step) {
    Loop scope;
    const auto start = code_.here();
    condition();
    code_.test();
    scope.breaks.push_back(code_.jump_if(Cond::equal));
    block(body, depth + 1, &scope);
    for (auto offset : scope.continues)
      code_.link(offset, code_.here());
    step();
    code_.link(code_.jump(), start);
    for (auto offset : scope.breaks)
      code_.link(offset, code_.here());
  }

  void block(const nir::Block &body, unsigned depth, Loop *enclosing) {
    if (depth >= 256)
      throw Rejection{"native control nesting limit exceeded"};
    const auto first = next_;
    for (const auto &stmt : body.stmts) {
      if (const auto *n = std::get_if<Stmt::Let>(&stmt.node)) {
        expression(*n->value);
        code_.save(declare(n->var));
      } else if (const auto *n = std::get_if<Stmt::AssignVar>(&stmt.node)) {
        expression(*n->value);
        code_.save(local(n->var));
      } else if (const auto *n = std::get_if<Stmt::ExprStmt>(&stmt.node)) {
        expression(*n->expr);
      } else if (const auto *n = std::get_if<Stmt::Return>(&stmt.node)) {
        if (n->value)
          expression(*n->value);
        code_.emit({0xc9, 0xc3}); // leave, ret
      } else if (const auto *n = std::get_if<Stmt::Unsafe>(&stmt.node)) {
        block(n->body, depth + 1, enclosing);
      } else if (const auto *n = std::get_if<Stmt::If>(&stmt.node)) {
        expression(*n->cond);
        code_.test();
        const auto otherwise = code_.jump_if(Cond::equal);
        block(n->then_body, depth + 1, enclosing);
        if (n->else_body) {
          const auto end = code_.jump();
          code_.link(otherwise, code_.here());
          block(*n->else_body, depth + 1, enclosing);
          code_.link(end, code_.here());
        } else {
          code_.link(otherwise, code_.here());
        }
      } else if (const auto *n = std::get_if<Stmt::While>(&stmt.node)) {
        loop(n->body, depth, [&] { expression(*n->cond); }, [] {});
      } else if (const auto *n = std::get_if<Stmt::For>(&stmt.node)) {
        expression(*n->start);
        const auto i = declare(n->var);
        code_.save(i);
        loop(
          n->body, depth,
          [&] {
            expression(*n->end);
            code_.emit({0x48, 0x89, 0xc1});
            code_.load(i);
            code_.binary(BinOp::Lt);
          },
          [&] {
            code_.load(i);
            code_.emit({0x48, 0x83, 0xc0, 1});
            code_.trap_if(Cond::overflow);
            code_.save(i);
          });
        next_ = i;
      } else if (enclosing && std::holds_alternative<Stmt::Break>(stmt.node)) {
        enclosing->breaks.push_back(code_.jump());
      } else if (enclosing && std::holds_alternative<Stmt::Continue>(stmt.node)) {
        enclosing->continues.push_back(code_.jump());
      } else {
        throw Rejection{"unsupported native statement"};
      }
    }
    next_ = first;
  }

public:
  Body(Object &object, Functions &targets, Function &fn)
      : object_(object), code_(object.text), targets_(targets), fn_(fn) {}

  void emit(const nir::Function &source) {
    if (source.params.size() > arguments.size())
      throw Rejection{"native functions accept at most six arguments"};
    fn_.start = code_.here();
    code_.emit({0x55, 0x48, 0x89, 0xe5, 0x48, 0x81, 0xec}); // save rbp, reserve frame
    const auto frame_size = code_.word();
    for (std::size_t i = 0; i < source.params.size(); ++i) {
      const auto &p = source.params[i];
      const auto slot = declare(p.var);
      code_.save(slot, arguments[i]);
      if (p.ty.kind == frontend::Ty::Kind::Bool) {
        code_.load(slot);
        code_.emit({0x0f, 0xb6, 0xc0, 0x3c, 1}); // low byte must be a canonical bool
        code_.trap_if(Cond::above);
        code_.save(slot);
      }
    }
    block(*source.body, 0, nullptr);
    if (source.ret.kind == frontend::Ty::Kind::Void)
      code_.emit({0xc9, 0xc3});
    else
      code_.emit({0x0f, 0x0b}); // no implicit value for an impossible fallthrough
    const auto bytes = (8U * high_ + 15U) & ~15U;
    code_.patch(frame_size, bytes);
    fn_.frame = bytes;
  }
};

Bytes compile(const freestanding::ValidatedProgram &plan) {
  Object object;
  Functions functions;
  for (const auto *fn : plan.reachable)
    functions.emplace(fn->qualified_name, Function{});
  auto &code = object.text;
  code.emit({0x55, 0x48, 0x89, 0xe5, 0xe8}); // aligned call to the checked entry
  const auto entry_call = code.word();
  code.emit({0x0f, 0x0b}); // the payload contract forbids returning to the loader
  object.function(boot::kUosX86_64PayloadEntrySymbol, 0);
  for (const auto *fn : plan.reachable) {
    auto &body = functions.at(fn->qualified_name);
    Body(object, functions, body).emit(*fn);
    for (const auto &[symbol, exported] : plan.exports)
      if (exported == fn)
        object.function(symbol, body.start);
  }
  auto &entry = functions.at(plan.entry->qualified_name);
  code.link(entry_call, entry.start);
  for (auto &[name, fn] : functions) {
    for (const auto &[site, target] : fn.calls)
      code.link(site, target->start);
    if (fn.stack(0) + (&fn == &entry ? 16 : 0) > stack_limit)
      throw Rejection{"native entry exceeds 4096 bytes of stack"};
  }
  return object.finish();
}
} // namespace

Emission emit(const nir::Program &program, const passes::RepOwnerResult &owners,
              const FreestandingEmitOptions &options) {
  auto plan = freestanding::validate(program, owners, options);
  if (auto *errors = std::get_if<std::vector<frontend::Diagnostic>>(&plan))
    return {{}, std::move(*errors), {}};
  const auto &checked = std::get<freestanding::ValidatedProgram>(plan);
  try {
    Emission result{compile(checked), {}, {}};
    for (const auto &[symbol, fn] : checked.exports)
      result.exports.push_back(symbol);
    return result;
  } catch (const Rejection &rejected) {
    auto error = freestanding::make_backend_error("NBL-BE-X86", "native x86-64 emission rejected",
                                                  checked.entry->span, rejected.reason,
                                                  "no native object was emitted");
    return {{}, {std::move(error)}, {}};
  }
}
} // namespace nebula::codegen::x86_64
