#pragma once

#include "nir/local_uses.hpp"
#include "nir/visit.hpp"
#include "passes/rep_owner_infer.hpp"

#include <optional>
#include <stdexcept>
#include <unordered_map>
#include <vector>

namespace nebula::passes::detail {

inline bool can_have_owner(const frontend::Ty& type) {
  using Kind = frontend::Ty::Kind;
  return !type.borrowed_record && (type.kind == Kind::Struct || type.kind == Kind::Enum ||
                                   type.kind == Kind::TypeParam);
}

inline StorageDecision constructor_storage(nir::PrefixKind kind) {
  switch (kind) {
  case nir::PrefixKind::Shared: return {RepKind::Heap, OwnerKind::Shared, {}};
  case nir::PrefixKind::Unique:
  case nir::PrefixKind::Heap:
  case nir::PrefixKind::Promote: return {RepKind::Heap, OwnerKind::Unique, {}};
  }
  throw std::logic_error("invalid constructor ownership");
}

// A returned owner can only change from a value to unique or shared, or
// from unique to shared. A region pointer never becomes a return contract.
inline bool merge_return(StorageDecision& out, const StorageDecision& source) {
  if (source.rep != RepKind::Heap || out.owner == OwnerKind::Shared ||
      out.owner == source.owner) return false;
  out = source;
  return true;
}

template <class Visit>
void visit_storage_statements(const nir::Block& block, bool in_region, const Visit& visit) {
  for (const auto& stmt : block.stmts) {
    visit(stmt, in_region);
    nir::visit_statement_parts(stmt, [](const nir::Expr&) {}, [&](const nir::Block& nested) {
      visit_storage_statements(nested, in_region || std::holds_alternative<nir::Stmt::Region>(stmt.node),
                               visit);
    });
  }
}

inline StorageDecision local_return_storage(const nir::Function& fn, const FuncRepOwner* locals) {
  StorageDecision result;
  if (!fn.body || fn.borrows.returns_ref() || fn.is_async || !can_have_owner(fn.ret)) return result;
  visit_storage_statements(*fn.body, false, [&](const nir::Stmt& stmt, bool in_region) {
    const auto* ret = std::get_if<nir::Stmt::Return>(&stmt.node);
    if (!ret || !ret->value) return;
    const auto& node = ret->value->node;
    if (const auto* prefix = std::get_if<nir::Expr::Prefix>(&node)) {
      merge_return(result, constructor_storage(prefix->kind));
    } else if (const auto* var = std::get_if<nir::Expr::VarRef>(&node); var && locals) {
      if (const auto* local = locals->local(var->var)) merge_return(result, *local);
    } else if (in_region && std::holds_alternative<nir::Expr::Construct>(node)) {
      merge_return(result, {RepKind::Heap, OwnerKind::Unique, {}});
    }
  });
  return result;
}

inline const StorageDecision* call_storage(const RepOwnerResult& result,
                                           const FuncRepOwner* caller,
                                           const nir::Expr::Call& call) {
  if (call.kind == nir::CallKind::Direct) {
    const auto* target = result.find(nir::call_target_identity(call));
    return target ? &target->returned : nullptr;
  }
  if (!caller) return nullptr;
  const auto found = caller->direct_results.find(call.callee_var);
  return found == caller->direct_results.end() ? nullptr : &found->second;
}

// Index only bindings and returns which forward an object. The local pass
// has finalized all variables, so these storage slots remain stable. Each
// slot can be promoted at most twice, even in a recursive call graph.
inline void propagate_return_storage(const nir::Program& program, RepOwnerResult& result) {
  std::vector<const StorageDecision*> pending;
  for (const auto& [_, fn] : result.by_function) {
    if (fn.returned.rep == RepKind::Heap) pending.push_back(&fn.returned);
  }
  result.has_heap_returns = !pending.empty();
  if (pending.empty()) return;

  std::unordered_map<const StorageDecision*, std::vector<StorageDecision*>> uses;
  for (const auto& item : program.items) {
    const auto* fn = std::get_if<nir::Function>(&item.node);
    if (!fn || !fn->body) continue;
    auto& storage = result.by_function.at(nir::function_identity(*fn));
    std::optional<nir::LocalUses> locals;
    const auto forward = [&](const nir::Expr& value, StorageDecision& destination) {
      if (!can_have_owner(value.ty)) return;
      const StorageDecision* source = nullptr;
      if (const auto* ref = std::get_if<nir::Expr::VarRef>(&value.node)) {
        source = storage.local(ref->var);
      } else if (const auto* call = std::get_if<nir::Expr::Call>(&value.node)) {
        source = call_storage(result, &storage, *call);
      }
      if (source && source != &destination) uses[source].push_back(&destination);
    };
    visit_storage_statements(*fn->body, false, [&](const nir::Stmt& stmt, bool) {
      if (const auto* let = std::get_if<nir::Stmt::Let>(&stmt.node)) {
        if (let->ty.kind == frontend::Ty::Kind::Callable) {
          const auto* ref = std::get_if<nir::Expr::VarRef>(&let->value->node);
          if (!ref || ref->var != 0) return;
          if (!locals) locals.emplace(*fn);
          if (!locals->called_only(let->var)) return;
          if (const auto* target = result.find(nir::varref_target_identity(*ref))) {
            uses[&target->returned].push_back(&storage.direct_results[let->var]);
          }
        } else if (!let->is_ref && can_have_owner(let->ty)) {
          forward(*let->value, storage.vars.at(let->var));
        }
      } else if (const auto* ret = std::get_if<nir::Stmt::Return>(&stmt.node);
                 ret && ret->value && !fn->is_async && !fn->borrows.returns_ref()) {
        forward(*ret->value, storage.returned);
      }
    });
  }

  while (!pending.empty()) {
    const auto* source = pending.back();
    pending.pop_back();
    const auto found = uses.find(source);
    if (found == uses.end()) continue;
    for (auto* destination : found->second) {
      if (merge_return(*destination, *source)) pending.push_back(destination);
    }
  }
}

} // namespace nebula::passes::detail
