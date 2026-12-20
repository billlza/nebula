#pragma once

#include "frontend/builtin_types.hpp"
#include "frontend/typed_ast.hpp"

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

// Walk the declared layout as well as explicit type arguments. Visiting each
// nominal definition once also handles a recursive enum containing a callback.
inline bool layout_contains(const Ty& root, const auto& structs, const auto& enums,
                            const auto& matches) {
  struct Part {
    const Ty* type;
    bool in_caller;
  };
  std::unordered_set<QualifiedName, QualifiedNameHash> seen;
  std::vector<Part> work{{&root, true}};
  while (!work.empty()) {
    const auto [type, in_caller] = work.back();
    work.pop_back();
    if (matches(*type, in_caller)) return true;
    // Type arguments use the caller's names. Field declarations use the
    // definition's own parameters, even if the names happen to coincide.
    for (const auto& arg : type->type_args) work.push_back({&arg, in_caller});
    if (!type->qualified_name || !seen.insert(*type->qualified_name).second) continue;
    if (auto it = structs.find(*type->qualified_name); it != structs.end()) {
      for (const auto& field : it->second.fields) work.push_back({&field.ty, false});
    }
    if (auto it = enums.find(*type->qualified_name); it != enums.end()) {
      for (const auto& variant : it->second.variants) work.push_back({&variant.payload, false});
    }
  }
  return false;
}

inline bool contains_callable(const TFunction& fn, const auto& structs, const auto& enums) {
  const auto callable = [](const Ty& ty, bool) { return ty.kind == Ty::Kind::Callable; };
  if (layout_contains(fn.ret, structs, enums, callable)) return true;
  return std::ranges::any_of(fn.params, [&](const auto& param) {
    return layout_contains(param.ty, structs, enums, callable);
  });
}

// Generic calls can precede the closure they instantiate, and a wrapper may
// rename a type parameter. Propagate only the parameters actually captured.
// Each (function, parameter) enters the queue at most once, including cycles.
class ClosureCopies {
  using Bindings = std::unordered_map<std::string, Ty>;
  struct Call {
    QualifiedName caller;
    Bindings types;
    Span span;
  };
  struct Requirement {
    QualifiedName function;
    std::string parameter;
  };

  std::unordered_map<QualifiedName, std::vector<Call>, QualifiedNameHash> callers_;
  std::unordered_map<QualifiedName, std::unordered_set<std::string>, QualifiedNameHash> required_;
  std::deque<Requirement> pending_;

public:
  void record_call(const QualifiedName& caller, const QualifiedName& callee, Bindings types, Span span) {
    // Scalar and callable arguments carry no move-only type or dependent layout.
    std::erase_if(types, [](const auto& entry) {
      const auto kind = entry.second.kind;
      return kind != Ty::Kind::TypeParam && kind != Ty::Kind::Struct && kind != Ty::Kind::Enum;
    });
    if (!types.empty()) callers_[callee].push_back({caller, std::move(types), std::move(span)});
  }

  bool copyable(const QualifiedName& owner, const Ty& value, const auto& structs, const auto& enums) {
    return !layout_contains(value, structs, enums, [&](const Ty& ty, bool in_caller) {
      if (in_caller && ty.kind == Ty::Kind::TypeParam && required_[owner].insert(ty.name).second) {
        pending_.push_back({owner, ty.name});
      }
      return is_task_ty(ty) || is_future_ty(ty);
    });
  }

  void validate(const auto& structs, const auto& enums, const auto& report) {
    while (!pending_.empty()) {
      const auto requirement = std::move(pending_.front());
      pending_.pop_front();
      const auto callers = callers_.find(requirement.function);
      if (callers == callers_.end()) continue;
      for (const auto& call : callers->second) {
        const auto type = call.types.find(requirement.parameter);
        if (type != call.types.end() && !copyable(call.caller, type->second, structs, enums)) {
          report(requirement.function, call.span);
        }
      }
    }
  }
};

} // namespace nebula::frontend
