#pragma once

#include "frontend/ast.hpp"
#include "frontend/borrow_contract.hpp"
#include "frontend/builtin_types.hpp"

#include <algorithm>
#include <memory>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace nebula::frontend {

inline bool has_record_parameter(const std::vector<Ty>& params) {
  return std::ranges::any_of(params, [](const Ty& ty) { return ty.borrowed_record != nullptr; });
}

inline bool invalid_record_field(const Ty& ty, bool by_ref) {
  if (!by_ref) return !is_copy_scalar(ty);
  return ty.borrowed_record || ty.kind == Ty::Kind::Void || ty.kind == Ty::Kind::Callable ||
         is_task_ty(ty) || is_future_ty(ty);
}

inline std::shared_ptr<const BorrowedRecord> resolve_record_layout(const Struct& st,
                                                                  const auto& error) {
  const bool has_refs = std::ranges::any_of(st.fields, [](const auto& f) {
    return !f.lifetime.empty();
  });
  if (!has_refs && st.lifetimes.empty()) return {};
  if (!has_refs || st.lifetimes.size() != 1 || !st.annotations.empty()) {
    error("NBL-T173", "a borrowed record requires one lifetime, ref fields and no annotations", st.span);
    return {};
  }
  auto layout = std::make_shared<BorrowedRecord>();
  std::unordered_set<std::string> names;
  for (const auto& field : st.fields) {
    if (!names.insert(field.name).second)
      error("NBL-T173", "duplicate borrowed record field: " + field.name, field.span);
    layout->by_ref.push_back(!field.lifetime.empty());
    if (field.lifetime.empty()) layout->owned_fields.push_back(field.name);
    else if (field.lifetime != st.lifetimes.front())
      error("NBL-T162", "undeclared field lifetime: '" + field.lifetime, field.span);
  }
  return layout;
}

// 'long: 'short permits shortening a loan from 'long to 'short. Walk the
// reverse graph once from the result, including equivalent names in cycles.
// No transitive closure matrix or recursive chain traversal is needed.
class LifetimeRelations {
  using Names = std::unordered_set<std::string>;
  Names names_;
  std::unordered_map<std::string, Names> parents_;

public:
  LifetimeRelations(const Function& fn, const auto& error) {
    for (const auto& name : fn.lifetimes) {
      if (!names_.insert(name).second) error("NBL-T161", "duplicate lifetime: '" + name, fn.span);
    }
    for (const auto& edge : fn.outlives) {
      if (!contains(edge.longer) || !contains(edge.shorter)) {
        error("NBL-T162", "undeclared lifetime in outlives relation", edge.span);
      } else if (edge.longer == edge.shorter ||
                 !parents_[edge.shorter].insert(edge.longer).second) {
        error("NBL-T172", "duplicate or reflexive lifetime relation", edge.span);
      }
    }
  }

  bool contains(const std::string& name) const { return names_.contains(name); }

  Names sources(const std::string& result) const {
    Names seen{result};
    std::vector<std::string> work{result};
    while (!work.empty()) {
      const auto it = parents_.find(work.back());
      work.pop_back();
      if (it == parents_.end()) continue;
      for (const auto& parent : it->second) {
        if (seen.insert(parent).second) work.push_back(parent);
      }
    }
    return seen;
  }
};

inline BorrowContract resolve_lifetimes(const Function& fn, const std::vector<Ty>& params,
                                        const Ty& result, const auto& error) {
  BorrowContract contract;
  if (fn.lifetimes.empty() && fn.outlives.empty() && !fn.returns_ref && !result.borrowed_record &&
      !has_record_parameter(params) &&
      std::ranges::none_of(fn.params, [](const auto& p) { return !p.lifetime.empty(); })) {
    return contract;
  }
  if (fn.is_async || fn.is_extern || fn.name.empty() || fn.name == "main" ||
      !fn.annotations.empty() || !fn.constraints.empty()) {
    error("NBL-T160", "borrow contracts require an ordinary named synchronous function", fn.span);
    return contract;
  }
  if (fn.returns_ref && invalid_record_field(result, true))
    error("NBL-T160", "this result type cannot be borrowed", fn.span);
  contract.record_result = result.borrowed_record != nullptr;
  const bool returns = contract.record_result || fn.returns_ref;
  const auto& output = contract.record_result ? fn.return_type->lifetime : fn.result_lifetime;
  LifetimeRelations relations(fn, error);
  const auto sources = relations.sources(output);
  std::unordered_set<std::string> used;
  std::vector<std::size_t> inputs;
  for (std::size_t i = 0; i < fn.params.size(); ++i) {
    const auto& p = fn.params[i];
    if (params[i].borrowed_record && (!p.is_ref || (!p.lifetime.empty() && !p.type.lifetime.empty())))
      error("NBL-T175", "pass a borrowed record by ref with at most one lifetime", p.span);
    if (!p.is_ref) continue;
    inputs.push_back(i);
    const auto& name = p.lifetime.empty() ? p.type.lifetime : p.lifetime;
    if (params[i].borrowed_record || !name.empty()) contract.bounded.push_back(i);
    if (name.empty()) continue;
    if (!relations.contains(name)) error("NBL-T162", "undeclared input lifetime: '" + name, p.span);
    used.insert(name);
    if (returns && sources.contains(name)) contract.result_sources.push_back(i);
  }
  for (const auto& name : fn.lifetimes) {
    if (!used.contains(name) && name != output)
      error("NBL-T163", "lifetime has no ref input: '" + name, fn.span);
  }
  if (!returns) return contract;
  if (output.empty()) {
    if (inputs.size() != 1) {
      error("NBL-T164", "a ref result needs one unambiguous ref input or a named lifetime", fn.span);
    } else {
      contract.result_sources = inputs;
      if (contract.bounded.empty()) contract.bounded = inputs;
    }
  } else if (!relations.contains(output) || contract.result_sources.empty()) {
    error("NBL-T162", "no ref input supplies return lifetime: '" + output, fn.span);
  }
  return contract;
}

} // namespace nebula::frontend
