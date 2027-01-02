#include "codegen/wasm_backend.hpp"
#include "codegen/wasm_match.hpp"
#include "codegen/wasm_operators.hpp"

#include <algorithm>
#include <optional>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace nebula::codegen::wasm {
namespace {

using frontend::Span;
using frontend::Ty;
using nir::Expr;
using nir::Function;
using nir::Stmt;

bool stack_value(const passes::StorageDecision &value) {
  return value.rep == passes::RepKind::Stack && value.owner == passes::OwnerKind::None &&
         value.region.empty();
}

// Assign indices in export and first-call order. The queue can grow during
// emission, including through recursive calls. Never iterate the hash maps.
class Functions {
  std::unordered_map<frontend::QualifiedName, const Function *, frontend::QualifiedNameHash> names_;
  std::unordered_map<const Function *, std::size_t> indices_;
  std::vector<const Function *> queue_;

public:
  explicit Functions(const nir::Program &program) {
    for (const auto &item : program.items) {
      const auto *fn = std::get_if<Function>(&item.node);
      if (fn && !names_.emplace(fn->qualified_name, fn).second)
        throw Rejection{fn->span, "ambiguous function identity"};
    }
  }

  const Function &resolve(const Expr::Call &call, const Span &span) const {
    if (call.kind != nir::CallKind::Direct || !call.resolved_callee || call.host_callback)
      throw Rejection{span, "expected a resolved direct call"};
    const auto it = names_.find(*call.resolved_callee);
    if (it == names_.end() || it->second->is_extern)
      throw Rejection{span, "host and external calls are unavailable in WebAssembly"};
    return *it->second;
  }

  std::size_t include(const Function &fn) {
    auto [it, inserted] = indices_.emplace(&fn, queue_.size());
    if (inserted) {
      if (queue_.size() >= 8192)
        throw Rejection{fn.span, "too many reachable functions"};
      queue_.push_back(&fn);
    }
    return it->second;
  }
  std::size_t size() const { return queue_.size(); }
  const Function &at(std::size_t i) const { return *queue_.at(i); }
};

class Body {
  struct Local {
    std::size_t id;
    Type type;
  };
  Functions &functions_;
  const ScalarTypes &types_;
  const passes::FuncRepOwner &storage_;
  const Function &fn_;
  std::unordered_map<nir::VarId, Local> vars_;
  std::vector<Type> locals_;
  std::optional<std::size_t> scratch_;
  Writer code_;
  static constexpr std::size_t max_depth = 256;

  Type scalar(const Ty &ty, const Span &span) const { return types_.scalar(ty, span); }

  Type result_type(const Ty &ty, const Span &span) const {
    return ty.kind == Ty::Kind::Void ? Type::Void : scalar(ty, span);
  }

  std::size_t temporary(Type type, const Span &span) {
    const auto index = fn_.params.size() + locals_.size();
    if (index >= 48000)
      throw Rejection{span, "excessive WebAssembly locals"};
    locals_.push_back(type);
    return index;
  }

  std::size_t declare(nir::VarId var, const Ty &ty, const Span &span, bool parameter = false) {
    const Type type = scalar(ty, span);
    const auto *place = storage_.local(var);
    if (!place || !stack_value(*place))
      throw Rejection{span, "expected a checked stack local"};
    const auto id = parameter ? vars_.size() : temporary(type, span);
    if (!vars_.emplace(var, Local{id, type}).second)
      throw Rejection{span, "duplicate WebAssembly local"};
    return id;
  }

  std::size_t local(nir::VarId var, Type type, const Span &span) const {
    const auto it = vars_.find(var);
    if (it == vars_.end() || it->second.type != type)
      throw Rejection{span, "unknown or inconsistent local type"};
    return it->second.id;
  }

  std::size_t scratch() {
    if (!scratch_) {
      scratch_ = temporary(Type::I64, fn_.span);
      temporary(Type::I64, fn_.span);
      temporary(Type::I64, fn_.span);
    }
    return *scratch_;
  }

  void binary(const Expr::Binary &part, const Span &span, std::size_t depth) {
    using B = nir::BinOp;
    const auto type = scalar(part.lhs->ty, span);
    if (type != scalar(part.rhs->ty, span))
      throw Rejection{span, "mismatched operand types"};
    expression(*part.lhs, depth);
    if (part.op == B::And || part.op == B::Or) {
      // A bitwise operation would evaluate a potentially trapping RHS.
      if (type != Type::I32)
        throw Rejection{span, "expected Boolean operands"};
      code_.begin(Op::If, Type::I32);
      if (part.op == B::And)
        expression(*part.rhs, depth);
      else
        code_.boolean(true);
      code_.op(Op::Else);
      if (part.op == B::Or)
        expression(*part.rhs, depth);
      else
        code_.boolean(false);
      code_.op(Op::End);
      return;
    }
    expression(*part.rhs, depth);
    if (type == Type::I64 &&
        (part.op == B::Add || part.op == B::Sub || part.op == B::Mul || part.op == B::Mod))
      checked_integer(code_, part.op, scratch());
    else
      code_.op(scalar_op(part.op, type, span));
  }

  void expression(const Expr &e, std::size_t depth) {
    if (depth >= max_depth)
      throw Rejection{e.span, "expression nesting exceeds backend limit"};
    const auto type = result_type(e.ty, e.span);
    if (auto *n = std::get_if<Expr::IntLit>(&e.node))
      code_.integer(n->value);
    else if (auto *n = std::get_if<Expr::FloatLit>(&e.node))
      code_.floating(n->value);
    else if (auto *n = std::get_if<Expr::BoolLit>(&e.node))
      code_.boolean(n->value);
    else if (auto *n = std::get_if<Expr::VarRef>(&e.node))
      code_.indexed(Op::Get, local(n->var, type, e.span));
    else if (auto *n = std::get_if<Expr::Unary>(&e.node)) {
      expression(*n->inner, depth + 1);
      code_.op(Op::Eqz);
    } else if (auto *n = std::get_if<Expr::Binary>(&e.node)) {
      binary(*n, e.span, depth + 1);
    } else if (auto *n = std::get_if<Expr::Construct>(&e.node)) {
      if (!n->args.empty() || !n->variant_index || !n->variant_name ||
          n->resolved_type != e.ty.qualified_name)
        throw Rejection{e.span, "expected a resolved payload-free variant"};
      types_.tag(code_, e.ty, *n->variant_index, *n->variant_name, e.span);
    } else if (auto *n = std::get_if<Expr::EnumIsVariant>(&e.node)) {
      if (n->enum_name != n->subject->ty.qualified_name)
        throw Rejection{e.span, "inconsistent enum test"};
      expression(*n->subject, depth + 1);
      types_.tag(code_, n->subject->ty, n->variant_index, n->variant_name, e.span);
      code_.op(Op::I64Eq);
    } else if (auto *n = std::get_if<Expr::Match>(&e.node)) {
      const auto subject = temporary(scalar(n->subject->ty, e.span), e.span);
      emit_match(code_, types_, *n, type, subject, e.span,
                 [&](const Expr &inner) { expression(inner, depth + 1); });
    } else if (auto *n = std::get_if<Expr::Call>(&e.node)) {
      const auto &target = functions_.resolve(*n, e.span);
      if (target.params.size() != n->args.size() || !frontend::ty_equal(e.ty, target.ret))
        throw Rejection{e.span, "incompatible call signature"};
      for (std::size_t i = 0; i < n->args.size(); ++i) {
        const auto &arg = *n->args[i];
        if (target.params[i].is_ref || !frontend::ty_equal(arg.ty, target.params[i].ty))
          throw Rejection{arg.span, "expected a scalar argument passed by value"};
        expression(arg, depth + 1);
      }
      code_.indexed(Op::Call, functions_.include(target));
    } else
      throw Rejection{e.span, "unsupported WebAssembly expression"};
  }

  // A loop owns three labels: exit, repeat and end-of-body. A continue
  // branches to end-of-body so a for loop still increments its counter.
  struct Loop {
    std::size_t body_depth;
  };
  void loop(const nir::Block &body, std::size_t depth, const auto &condition, const auto &step) {
    code_.begin(Op::Block);
    code_.begin(Op::Loop);
    condition();
    code_.op(Op::Eqz);
    code_.indexed(Op::BrIf, 1);
    code_.begin(Op::Block);
    block(body, depth + 3, Loop{depth + 3});
    code_.op(Op::End);
    step();
    code_.indexed(Op::Br, 0);
    code_.op(Op::End);
    code_.op(Op::End);
  }

  void block(const nir::Block &body, std::size_t depth, std::optional<Loop> enclosing) {
    if (depth >= max_depth)
      throw Rejection{body.span, "control nesting exceeds backend limit"};
    for (const auto &s : body.stmts) {
      if (!s.annotations.empty())
        throw Rejection{s.span, "unsupported statement annotation"};
      if (auto *n = std::get_if<Stmt::Let>(&s.node)) {
        if (n->is_ref || n->shared)
          throw Rejection{s.span, "references require a memory model"};
        expression(*n->value, 0);
        code_.indexed(Op::Set, declare(n->var, n->ty, s.span));
      } else if (auto *n = std::get_if<Stmt::AssignVar>(&s.node)) {
        expression(*n->value, 0);
        code_.indexed(Op::Set, local(n->var, scalar(n->ty, s.span), s.span));
      } else if (auto *n = std::get_if<Stmt::ExprStmt>(&s.node)) {
        expression(*n->expr, 0);
        if (n->expr->ty.kind != Ty::Kind::Void)
          code_.op(Op::Drop);
      } else if (auto *n = std::get_if<Stmt::Return>(&s.node)) {
        if (n->value)
          expression(*n->value, 0);
        code_.op(Op::Return);
      } else if (auto *n = std::get_if<Stmt::If>(&s.node)) {
        expression(*n->cond, 0);
        code_.begin(Op::If);
        block(n->then_body, depth + 1, enclosing);
        if (n->else_body) {
          code_.op(Op::Else);
          block(*n->else_body, depth + 1, enclosing);
        }
        code_.op(Op::End);
      } else if (auto *n = std::get_if<Stmt::While>(&s.node)) {
        loop(n->body, depth, [&] { expression(*n->cond, 0); }, [] {});
      } else if (auto *n = std::get_if<Stmt::For>(&s.node)) {
        expression(*n->start, 0);
        const auto i = declare(n->var, n->var_ty, s.span);
        code_.indexed(Op::Set, i);
        loop(
          n->body, depth,
          [&] {
            code_.indexed(Op::Get, i);
            expression(*n->end, 0);
            code_.op(Op::I64Lt);
          },
          [&] {
            code_.indexed(Op::Get, i);
            code_.integer(1);
            checked_integer(code_, nir::BinOp::Add, scratch());
            code_.indexed(Op::Set, i);
          });
      } else if (enclosing && (std::holds_alternative<Stmt::Break>(s.node) ||
                               std::holds_alternative<Stmt::Continue>(s.node))) {
        const auto exit = std::holds_alternative<Stmt::Break>(s.node);
        code_.indexed(Op::Br, depth - enclosing->body_depth + (exit ? 2 : 0));
      } else
        throw Rejection{s.span, "unsupported WebAssembly statement"};
    }
  }

public:
  Body(Functions &functions, const ScalarTypes &types, const passes::FuncRepOwner &storage,
       const Function &fn)
      : functions_(functions), types_(types), storage_(storage), fn_(fn) {}

  void write(Writer &signatures, Writer &bodies) {
    if (!fn_.body || fn_.is_async || fn_.is_extern || !fn_.type_params.empty() ||
        fn_.params.size() > 256 || fn_.has_local_refs || storage_.returns_ref ||
        !stack_value(storage_.returned))
      throw Rejection{fn_.span, "expected a synchronous scalar function with stack storage"};
    for (const auto &tag : fn_.annotations)
      if (tag != "export" && tag != "abi_c")
        throw Rejection{fn_.span, "unsupported WebAssembly function annotation"};
    signatures.byte(0x60);
    signatures.count(fn_.params.size());
    for (const auto &param : fn_.params) {
      if (param.is_ref || param.shared_capture)
        throw Rejection{param.span, "unsupported reference"};
      const auto type = scalar(param.ty, param.span);
      signatures.type(type);
      const auto id = declare(param.var, param.ty, param.span, true);
      if (type == Type::I32) {
        code_.indexed(Op::Get, id);
        code_.boolean(true);
        code_.op(Op::GtU);
        code_.trap_if();
      }
    }
    const auto result = result_type(fn_.ret, fn_.span);
    signatures.count(result == Type::Void ? 0 : 1);
    if (result != Type::Void)
      signatures.type(result);
    block(*fn_.body, 0, std::nullopt);
    // An if whose two arms both return may still have a syntactic join.
    if (result != Type::Void)
      code_.op(Op::Trap);
    code_.op(Op::End);

    Writer body;
    body.count(locals_.size());
    for (const auto type : locals_) {
      body.count(1);
      body.type(type);
    }
    body.append(code_.data());
    bodies.sized(body.data());
  }
};

void vector_section(Writer &module, std::uint8_t id, std::size_t count, const Writer &elements) {
  Writer section;
  section.count(count);
  section.append(elements.data());
  module.section(id, section);
}

} // namespace

Emission emit(const nir::Program &program, const passes::RepOwnerResult &owners,
              std::string_view root_package) {
  try {
    Functions functions(program);
    const ScalarTypes types(program);
    std::unordered_set<std::string> names;
    Writer exports, signatures, indices, bodies;
    for (const auto &item : program.items) {
      const auto *fn = std::get_if<Function>(&item.node);
      if (!fn || (!root_package.empty() && fn->qualified_name.package_name != root_package))
        continue;
      if (std::ranges::find(fn->annotations, "export") == fn->annotations.end())
        continue;
      if (std::ranges::find(fn->annotations, "abi_c") == fn->annotations.end())
        throw Rejection{fn->span, "expected an explicit scalar export signature"};
      if (fn->ret.kind == Ty::Kind::Enum || std::ranges::any_of(fn->params, [](const auto &param) {
            return param.ty.kind == Ty::Kind::Enum;
          }))
        throw Rejection{fn->span, "enum tags are private to the WebAssembly module"};
      if (!names.insert(fn->name).second)
        throw Rejection{fn->span, "duplicate export: " + fn->name};
      exports.sized(fn->name);
      exports.byte(0); // function export
      exports.count(functions.include(*fn));
    }
    if (names.empty())
      throw Rejection{{}, "no @export @abi_c functions in the root package"};
    for (std::size_t i = 0; i < functions.size(); ++i) {
      const auto &fn = functions.at(i);
      const auto *storage = owners.find(nir::function_identity(fn));
      if (!storage)
        throw Rejection{fn.span, "missing ownership analysis for " + fn.name};
      indices.count(i);
      Body(functions, types, *storage, fn).write(signatures, bodies);
    }
    Writer module;
    module.append(header);
    vector_section(module, 1, functions.size(), signatures);
    vector_section(module, 3, functions.size(), indices);
    vector_section(module, 7, names.size(), exports);
    vector_section(module, 10, functions.size(), bodies);
    return std::move(module).finish();
  } catch (const Rejection &failure) {
    return failure;
  }
}

} // namespace nebula::codegen::wasm
