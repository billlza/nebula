#pragma once

#include "frontend/builtin_types.hpp"
#include "frontend/typed_ast.hpp"
#include "frontend/typed_builders.hpp"
#include "frontend/value_layout.hpp"

#include <algorithm>
#include <deque>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace nebula::frontend {

// Local binding IDs increase across an enclosing function and its literals.
// Resolve by binding identity so shadowed names never share an environment.
class ClosureCaptures {
  struct Frame {
    LocalBindingId first_local;
    std::unordered_set<LocalBindingId> seen;
    std::vector<TParam> captures;
  };
  std::vector<Frame> frames_;

public:
  void enter(LocalBindingId first_local) { frames_.push_back({first_local, {}, {}}); }

  void observe(const std::string& name, const Ty& ty, LocalBindingId id, bool by_ref,
               const Span& span) {
    // A nested closure can outlive the intermediate function that creates it.
    // Each intervening environment needs its own snapshot of the binding.
    for (auto it = frames_.rbegin(); it != frames_.rend(); ++it) {
      if (id >= it->first_local) break;
      if (it->seen.insert(id).second) {
        it->captures.push_back(TParam{span, by_ref, name, ty, id});
      }
    }
  }

  std::vector<TParam> leave() {
    auto result = std::move(frames_.back().captures);
    frames_.pop_back();
    return result;
  }
};

// Explicit loans change how existing free bindings are captured. Unlisted
// values still snapshot and a shadowing parameter cannot satisfy the list.
inline void bind_captures(const Function& fn, std::vector<TParam> captures,
                          TExpr::Closure& closure, TFunction& body, const auto& check_copy,
                          const auto& read, const auto& error) {
  std::unordered_map<std::string, const CaptureLoan*> requested;
  for (const auto& loan : fn.capture_loans) {
    if (!requested.emplace(loan.name, &loan).second)
      error("NBL-T185", "duplicate capture: " + loan.name, loan.span);
  }
  body.params.reserve(body.params.size() + captures.size());
  for (auto& param : captures) {
    auto mode = CaptureMode::Snapshot;
    if (const auto found = requested.find(param.name); found != requested.end()) {
      if (param.ty.kind == Ty::Kind::Callable || is_task_ty(param.ty) || is_future_ty(param.ty))
        error("NBL-T185", "cannot borrow a callable or an async handle: " + param.name, param.span);
      param.shared = found->second->shared;
      mode = param.shared ? CaptureMode::Shared : CaptureMode::Exclusive;
      body.borrows.bounded.push_back(body.params.size());
      body.borrows.scoped_async = fn.is_async;
      requested.erase(found);
    } else if (param.is_ref) {
      error("NBL-T141", "cannot capture ref binding: " + param.name, param.span);
    }
    // Move-only resources must stay out of all capture environments,
    // including generic records instantiated after the literal.
    if (!check_copy(param.ty))
      error("NBL-T142", "cannot copy a task or future into a closure: " + param.name, param.span);
    auto operand = make_var_ref_expr(param.name, param.ty, param.span, param.binding_id);
    read(*operand, param.span);
    closure.captures.push_back(std::move(operand));
    if (!fn.capture_loans.empty()) closure.modes.push_back(mode);
    // Public arguments precede the environment in all escape summaries.
    // A suspended invocation owns its snapshots and borrows explicit loans.
    param.is_ref = !fn.is_async || mode != CaptureMode::Snapshot;
    body.params.push_back(std::move(param));
  }
  for (const auto& loan : fn.capture_loans) {
    if (requested.contains(loan.name))
      error("NBL-T185", "capture does not name a free binding: " + loan.name, loan.span);
  }
}

inline bool contains_callable(const TFunction& fn, const auto& structs, const auto& enums) {
  const auto callable = [](const Ty& ty, bool) { return ty.kind == Ty::Kind::Callable; };
  if (layout_contains(fn.ret, structs, enums, callable)) return true;
  return std::ranges::any_of(fn.params, [&](const auto& param) {
    return layout_contains(param.ty, structs, enums, callable);
  });
}

inline void check_native_callbacks(const auto& programs, const auto& structs, const auto& enums,
                                   const auto& report) {
  for (const auto& program : programs) {
    for (const auto& item : program.items) {
      const auto* fn = std::get_if<TFunction>(&item.node);
      if (fn && fn->is_extern && contains_callable(*fn, structs, enums)) report(*fn);
    }
  }
}

enum class CopyUse { Capture, SelfReference, OwnedResult };

// Never infer ownership from a missing nominal definition. Dynamic
// receivers and native handles may hide storage outside their visible fields.
inline bool owned_component(const Ty& ty, const auto& structs, const auto& enums) {
  if (is_copy_scalar(ty) || ty.kind == Ty::Kind::Void || ty.kind == Ty::Kind::TypeParam) return true;
  if (!ty.qualified_name || ty.borrowed_record) return false;
  const auto& name = *ty.qualified_name;
  if (name.package_name == "std") return matches_std_name(ty.qualified_name, "result", "Result");
  if (ty.kind == Ty::Kind::Enum) return enums.contains(name);
  return ty.kind == Ty::Kind::Struct && structs.contains(name) &&
         !is_non_constructible_runtime_backed_struct(name) && !is_nebula_db_postgres_handle_struct_name(name);
}

inline bool invalid_copy(const Ty& ty, CopyUse use) {
  if (is_async_handle(ty)) return true;
  return use == CopyUse::SelfReference &&
         (ty.borrowed_record || ty.kind == Ty::Kind::Void || ty.kind == Ty::Kind::Callable);
}

// Generic calls can precede the body they instantiate, and a wrapper may
// rename a type parameter. Each (function, parameter, use) enters the queue
// at most once, including cycles.
class CopyRequirements {
  using Bindings = std::unordered_map<std::string, Ty>;
  struct Call {
    QualifiedName caller;
    Bindings types;
    Span span;
  };
  struct Requirement {
    QualifiedName function;
    std::string parameter;
    CopyUse use;
  };

  std::unordered_map<QualifiedName, std::vector<Call>, QualifiedNameHash> callers_;
  using Parameters = std::unordered_map<CopyUse, std::unordered_set<std::string>>;
  std::unordered_map<QualifiedName, Parameters, QualifiedNameHash> required_;
  std::deque<Requirement> pending_;

public:
  void record_call(const QualifiedName& caller, const QualifiedName& callee, Bindings types, Span span) {
    std::erase_if(types, [](const auto& entry) { return is_copy_scalar(entry.second); });
    if (!types.empty()) callers_[callee].push_back({caller, std::move(types), std::move(span)});
  }

  bool copyable(const QualifiedName& owner, const Ty& value, const auto& structs, const auto& enums,
                CopyUse use = CopyUse::Capture) {
    if (is_copy_scalar(value)) return true;
    std::vector<const Ty*> parameters;
    if (layout_contains(value, structs, enums, [&](const Ty& ty, bool in_caller) {
          if (in_caller && ty.kind == Ty::Kind::TypeParam) parameters.push_back(&ty);
          if (use == CopyUse::OwnedResult) return !owned_component(ty, structs, enums);
          return invalid_copy(ty, use);
        })) return false;
    // Do not impose partial obligations for an already rejected layout.
    for (const auto* param : parameters) {
      if (required_[owner][use].insert(param->name).second)
        pending_.push_back({owner, param->name, use});
    }
    return true;
  }

  void validate(const auto& structs, const auto& enums, const auto& report) {
    while (!pending_.empty()) {
      const auto requirement = std::move(pending_.front());
      pending_.pop_front();
      const auto callers = callers_.find(requirement.function);
      if (callers == callers_.end()) continue;
      for (const auto& call : callers->second) {
        const auto type = call.types.find(requirement.parameter);
        if (type != call.types.end() &&
            !copyable(call.caller, type->second, structs, enums, requirement.use)) {
          report(requirement.function, call.span, requirement.use);
        }
      }
    }
  }
};

} // namespace nebula::frontend
