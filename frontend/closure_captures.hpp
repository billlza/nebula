#pragma once

#include "frontend/builtin_types.hpp"
#include "frontend/typed_ast.hpp"
#include "frontend/typed_builders.hpp"
#include "frontend/value_layout.hpp"

#include <algorithm>
#include <deque>
#include <stdexcept>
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

enum class CopyUse { Capture, SelfReference, OwnedResult, CaptureStorage, PinnedStorage, VectorElement, JoinedField };

inline std::pair<const char*, const char*> copy_diagnostic(CopyUse use) {
  switch (use) {
    case CopyUse::CaptureStorage: return {"NBL-T260", "capture needs independent storage in "};
    case CopyUse::OwnedResult: return {"NBL-T252", "cannot prove ownership of generic result in "};
    case CopyUse::PinnedStorage: return {"NBL-T270", "unsupported pinned element in "};
    case CopyUse::VectorElement: return {"NBL-T273", "vector element needs an owned, copyable value in "};
    case CopyUse::JoinedField: return {"NBL-T274", "expected an owned non-Void result in "};
    case CopyUse::SelfReference: return {"NBL-T242", "unsupported self-referencing storage in "};
    case CopyUse::Capture: return {"NBL-T142", "cannot copy a task or future into a closure in "};
  }
  throw std::logic_error("unknown copy requirement");
}

// The list selects a policy for an existing free binding. Unlisted
// values still snapshot and a shadowing parameter cannot satisfy the list.
inline void bind_captures(const Function& fn, std::vector<TParam> captures,
                          TExpr::Closure& closure, TFunction& body, const auto& check_copy,
                          const auto& read, const auto& error) {
  std::unordered_map<std::string, const CaptureSpec*> requested;
  for (const auto& loan : fn.capture_specs) {
    if (!requested.emplace(loan.name, &loan).second)
      error("NBL-T185", "duplicate capture: " + loan.name, loan.span);
  }
  body.params.reserve(body.params.size() + captures.size());
  for (auto& param : captures) {
    auto mode = CaptureMode::Snapshot;
    if (const auto found = requested.find(param.name); found != requested.end()) {
      mode = found->second->mode;
      if (is_capture_loan(mode)) {
        if (param.ty.kind == Ty::Kind::Callable || is_async_handle(param.ty))
          error("NBL-T185", "cannot borrow a callable or an async handle: " + param.name, param.span);
        param.shared = mode == CaptureMode::Shared;
        body.borrows.scoped_async = fn.is_async;
      }
      param.shared_capture = mode == CaptureMode::SharedState;
      // The lifted body must never retain references into its environment.
      if (!fn.is_async || is_capture_loan(mode) || param.shared_capture)
        body.borrows.bounded.push_back(body.params.size());
      requested.erase(found);
    } else if (param.is_ref) {
      error("NBL-T141", "cannot capture ref binding: " + param.name, param.span);
    }
    // Move-only resources must stay out of all capture environments,
    // including generic records instantiated after the literal.
    const auto use = takes_owned_copy(mode) ? CopyUse::CaptureStorage : CopyUse::Capture;
    if (!check_copy(param.ty, use)) {
      if (takes_owned_copy(mode))
        error("NBL-T260", "capture needs independent storage: " + param.name, param.span);
      else
        error("NBL-T142", "cannot copy a task or future into a closure: " + param.name, param.span);
    }
    auto operand = make_var_ref_expr(param.name, param.ty, param.span, param.binding_id);
    read(*operand, param.span);
    closure.captures.push_back(std::move(operand));
    if (!fn.capture_specs.empty()) closure.modes.push_back(mode);
    // Public arguments precede the environment in all escape summaries.
    // A suspended invocation owns its snapshots and borrows explicit loans.
    param.is_ref = !fn.is_async || is_capture_loan(mode) || param.shared_capture;
    body.params.push_back(std::move(param));
  }
  for (const auto& loan : fn.capture_specs) {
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

inline bool invalid_storage_component(const Ty& ty, const auto& structs, const auto& enums) {
  return ty.kind == Ty::Kind::Void || !owned_component(ty, structs, enums);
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

  void require(const QualifiedName& owner, const std::string& parameter, CopyUse use) {
    if (required_[owner][use].insert(parameter).second)
      pending_.push_back({owner, parameter, use});
  }

  bool copyable(const QualifiedName& owner, const Ty& value, const auto& structs, const auto& enums,
                CopyUse use = CopyUse::Capture) {
    if (is_copy_scalar(value)) return true;
    std::vector<const Ty*> parameters;
    if (layout_contains(value, structs, enums, [&](const Ty& ty, bool in_caller) {
          if (in_caller && ty.kind == Ty::Kind::TypeParam) parameters.push_back(&ty);
          // A returned or nested vector copies its buffer. Its arguments
          // and their nominal fields are still checked by the layout walk.
          if ((use == CopyUse::OwnedResult || use == CopyUse::VectorElement) &&
              ty.qualified_name && is_vector_name(*ty.qualified_name)) return false;
          if (use == CopyUse::CaptureStorage || use == CopyUse::VectorElement) {
            // Copying a pinned owner duplicates the complete block and
            // rebinds the interior pointer. Still validate its payload.
            if (ty.qualified_name && is_pinned_name(*ty.qualified_name)) return false;
            return ty.kind == Ty::Kind::Void || !owned_component(ty, structs, enums);
          }
          if (use == CopyUse::PinnedStorage || use == CopyUse::JoinedField)
            return invalid_storage_component(ty, structs, enums);
          if (use == CopyUse::OwnedResult) return !owned_component(ty, structs, enums);
          return invalid_copy(ty, use);
        })) return false;
    // Do not impose partial obligations for an already rejected layout.
    for (const auto* param : parameters) require(owner, param->name, use);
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
