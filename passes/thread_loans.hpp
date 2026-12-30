#pragma once

#include "frontend/value_layout.hpp"
#include "nir/runtime_ops.hpp"
#include "nir/visit.hpp"

#include <algorithm>
#include <optional>
#include <span>
#include <string>
#include <type_traits>
#include <unordered_map>
#include <unordered_set>
#include <variant>
#include <vector>

namespace nebula::passes::detail {

// A lifetime proof alone does not make a coroutine safe to run on a
// worker. Inspect both the stored arguments and every reachable callee.
// These indices are built only for programs that use a threaded join.
class ThreadLoans {
  using Ty = frontend::Ty;
  using Function = nir::Function;
  using Expr = nir::Expr;
public:
  struct Issue {
    std::string message;
    frontend::Span origin;
  };

private:
  struct Record { std::span<const nir::Field> fields; };
  struct Sum { std::span<const nir::Variant> variants; };
  template <class T>
  using Index = std::unordered_map<frontend::QualifiedName, T, frontend::QualifiedNameHash>;
  Index<Record> records_;
  Index<Sum> sums_;
  std::unordered_set<const Function*> verified_;

  static bool shared_vector(const nir::Param& param) {
    const auto& ty = param.ty;
    return param.is_ref && param.shared && !param.shared_capture &&
           ty.kind == Ty::Kind::Struct && ty.qualified_name &&
           frontend::is_vector_name(*ty.qualified_name) && ty.type_args.size() == 1 &&
           frontend::is_copy_scalar(ty.type_args.front());
  }

  static bool passes_shared_vector(const Function& target, const Expr::Call& call, std::size_t i) {
    return call.kind == nir::CallKind::Direct && i < target.params.size() &&
           i < call.args_ref.size() && call.args_ref[i] && shared_vector(target.params[i]) &&
           frontend::ty_equal(target.params[i].ty, call.args[i]->ty);
  }

  // A worker can only read through its own shared binding. A field,
  // temporary, owned vector or opaque generic argument needs another proof.
  static bool shared_input(const Function& fn, const Expr& value) {
    const auto* ref = std::get_if<Expr::VarRef>(&value.node);
    if (!ref || !value.ty.qualified_name || !frontend::is_vector_name(*value.ty.qualified_name))
      return false;
    return std::ranges::any_of(fn.params, [&](const auto& param) {
      return param.var == ref->var && shared_vector(param);
    });
  }

  static bool vector_query(const Function& fn, const Expr::Call& call) {
    return call.kind == nir::CallKind::Direct && call.resolved_callee &&
           frontend::is_vector_query(*call.resolved_callee) && !call.args.empty() &&
           call.args_ref.size() == call.args.size() && call.args_ref.front() &&
           shared_input(fn, *call.args.front());
  }

  bool transferable(const Ty& value, bool generic) const {
    if (frontend::is_copy_scalar(value) || value.kind == Ty::Kind::Void) return true;
    // The runtime stores both alternatives inline. Neither carries a
    // reference into the vector, even after the worker has returned.
    if (value.kind == Ty::Kind::Enum &&
        frontend::matches_std_name(value.qualified_name, "result", "Result") &&
        value.type_args.size() == 2 && frontend::is_copy_scalar(value.type_args[0]) &&
        value.type_args[1].kind == Ty::Kind::String) return true;
    return !frontend::layout_contains(value, records_, sums_, [&](const Ty& ty, bool in_caller) {
      if (ty.kind == Ty::Kind::TypeParam) return in_caller && !generic;
      // Boxed enum payloads may share storage. A field projection
      // through them needs a separate argument for exclusivity.
      if (ty.kind == Ty::Kind::Enum) return true;
      return !frontend::owned_component(ty, records_, sums_);
    });
  }

  std::optional<Issue> check_body(const Function& fn, const auto& resolve, auto& pending) const {
    if (!fn.body || fn.is_extern || !fn.annotations.empty())
      return Issue{"unverified worker call to " + fn.name, fn.span};
    if (fn.borrows.returns_loan() || !transferable(fn.ret, true))
      return Issue{"worker call has a non-transferable result: " + fn.name, fn.span};
    for (const auto& param : fn.params) {
      if (shared_vector(param)) continue;
      if (param.shared_capture || !transferable(param.ty, true))
        return Issue{"worker cannot transfer parameter or capture " + param.name, param.span};
    }
    std::optional<Issue> issue;
    nir::walk_block_exprs(*fn.body, [&](const Expr& value, const auto& part) {
      if (issue) return;
      using N = std::decay_t<decltype(part)>;
      if constexpr (std::is_same_v<N, Expr::VarRef>) {
        if (shared_input(fn, value)) return;
      }
      if constexpr (std::is_same_v<N, Expr::Call>) {
        if (nir::is_direct_std_call(part, "task", "yield_now")) return;
        if (value.ty.kind == Ty::Kind::Int && nir::text_query(part)) return;
        if (vector_query(fn, part) && transferable(value.ty, false)) return;
        const auto* target = resolve(part);
        if (!target || target->qualified_name.package_name == "std") {
          issue = Issue{"unsupported worker call to " + part.callee, value.span};
          return;
        }
        for (std::size_t i = 0; i < part.args.size(); ++i) {
          if (shared_input(fn, *part.args[i]) && !passes_shared_vector(*target, part, i)) {
            issue = Issue{"worker requires an explicit shared vector parameter", part.args[i]->span};
            return;
          }
        }
        pending.push_back(target);
      }
      const auto& ty = value.ty;
      if (!transferable(frontend::is_future_ty(ty) ? ty.type_args.front() : ty, true))
        issue = Issue{"worker uses a non-transferable value", value.span};
    });
    return issue;
  }

public:
  explicit ThreadLoans(const nir::Program& program) {
    for (const auto& item : program.items) {
      if (const auto* record = std::get_if<nir::StructDef>(&item.node))
        records_.emplace(record->qualified_name, Record{record->fields});
    }
  }

  std::optional<Issue> check(const Function& worker, const Expr::Call& call, const auto& resolve) {
    if (!worker.is_async || !worker.borrows.scoped_async)
      return Issue{"worker requires a scoped async contract", worker.span};
    // Direct generic workers are checked again at every concrete call.
    // An indirect literal may have additional environment arguments.
    if (call.kind == nir::CallKind::Indirect && !worker.type_params.empty())
      return Issue{"generic closure environment is not concrete", worker.span};
    for (std::size_t i = 0; i < call.args.size(); ++i) {
      const auto& arg = call.args[i];
      if (passes_shared_vector(worker, call, i)) continue;
      if (!transferable(arg->ty, false))
        return Issue{"worker argument lacks a concrete transferable layout", arg->span};
    }
    std::vector<const Function*> pending{&worker};
    std::unordered_set<const Function*> reached;
    while (!pending.empty()) {
      const auto* fn = pending.back();
      pending.pop_back();
      if (verified_.contains(fn) || !reached.insert(fn).second) continue;
      if (auto issue = check_body(*fn, resolve, pending)) return issue;
    }
    // Commit the whole reachable set at once. A cycle cannot hide a
    // later edge to a native function or an unresolved callback.
    verified_.insert(reached.begin(), reached.end());
    return std::nullopt;
  }
};

} // namespace nebula::passes::detail
