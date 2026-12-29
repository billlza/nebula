#pragma once

#include "frontend/value_layout.hpp"
#include "nir/runtime_ops.hpp"
#include "nir/visit.hpp"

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

  bool transferable(const Ty& value, bool generic) const {
    if (frontend::is_copy_scalar(value) || value.kind == Ty::Kind::Void) return true;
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
      if (param.shared_capture || !transferable(param.ty, true))
        return Issue{"worker cannot transfer parameter or capture " + param.name, param.span};
    }
    std::optional<Issue> issue;
    nir::walk_block_exprs(*fn.body, [&](const Expr& value, const auto& part) {
      if (issue) return;
      using N = std::decay_t<decltype(part)>;
      if constexpr (std::is_same_v<N, Expr::Call>) {
        if (nir::is_direct_std_call(part, "task", "yield_now")) return;
        if (value.ty.kind == Ty::Kind::Int && nir::text_query(part)) return;
        const auto* target = resolve(part);
        if (!target || target->qualified_name.package_name == "std") {
          issue = Issue{"unsupported worker call to " + part.callee, value.span};
          return;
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
    for (const auto& arg : call.args) {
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
