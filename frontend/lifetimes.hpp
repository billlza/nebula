#pragma once

#include "frontend/ast.hpp"
#include "frontend/borrow_contract.hpp"
#include "frontend/builtin_types.hpp"

#include <algorithm>
#include <iterator>
#include <memory>
#include <string>
#include <tuple>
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

// 'long: 'short permits shortening a loan from 'long to 'short. Walk the
// reverse graph once per distinct result lifetime, including equivalent names in cycles.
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
  contract.closure_result = fn.return_type && fn.return_type->callable_ret &&
                            !fn.return_type->lifetimes.empty();
  if (!contract.closure_result && fn.lifetimes.empty() && fn.outlives.empty() &&
      !fn.returns_ref && !result.borrowed_record && !has_record_parameter(params) &&
      std::ranges::none_of(fn.params, [](const auto& p) { return p.shared || !p.lifetime.empty(); }))
    return contract;
  contract.scoped_async = fn.is_async && !fn.lifetimes.empty() && !fn.returns_ref &&
                          !result.borrowed_record && std::ranges::all_of(fn.params, [](const auto& p) {
                            return !p.is_ref || !p.lifetime.empty() || !p.type.lifetimes.empty();
                          });
  if ((fn.is_async && !contract.scoped_async) || fn.is_extern || fn.name.empty() ||
      fn.name == "main" || !fn.annotations.empty() || !fn.constraints.empty()) {
    error("NBL-T160", "borrow contracts require a named function and explicit async loans", fn.span);
    return contract;
  }
  if (contract.closure_result && (fn.is_async || fn.returns_ref || !result.callable_ret ||
      is_async_handle(*result.callable_ret))) {
    error("NBL-T250", "borrowed closures require a synchronous factory and an owned result", fn.span);
    return {};
  }
  if (fn.returns_ref && invalid_record_field(result, true))
    error("NBL-T160", "this result type cannot be borrowed", fn.span);

  contract.record_result = result.borrowed_record != nullptr;
  contract.shared_result = fn.returns_shared;
  LifetimeRelations relations(fn, error);
  std::unordered_map<std::string, std::vector<LoanSource>> inputs;
  std::vector<std::size_t> references;
  for (std::size_t i = 0; i < fn.params.size(); ++i) {
    const auto& p = fn.params[i];
    const auto* layout = params[i].borrowed_record.get();
    if (layout && (!p.is_ref || (!p.lifetime.empty() && !p.type.lifetimes.empty())))
      error("NBL-T175", "pass a borrowed record by ref without two sets of lifetimes", p.span);
    if (!p.is_ref) continue;
    references.push_back(i);
    if (layout || p.shared || !p.lifetime.empty()) contract.bounded.push_back(i);
    if (p.shared) {
      contract.shared_inputs.resize(params.size());
      contract.shared_inputs[i] = true;
    }
    const auto bind = [&](const std::string& name, const std::string& path) {
      if (!relations.contains(name)) error("NBL-T162", "undeclared input lifetime: '" + name, p.span);
      inputs[name].push_back({i, path});
    };
    if (!p.lifetime.empty()) bind(p.lifetime, {});
    if (layout && p.type.lifetimes.size() == layout->arity) {
      for (const auto& slot : layout->slots)
        bind(p.type.lifetimes.at(slot.lifetime), slot.path);
    }
  }

  std::vector<std::string> outputs;
  if (fn.returns_ref) outputs.push_back(fn.result_lifetime);
  if (contract.closure_result) {
    outputs = fn.return_type->lifetimes;
    if (std::unordered_set<std::string>(outputs.begin(), outputs.end()).size() != outputs.size())
      error("NBL-T250", "duplicate capture lifetime in callable result", fn.return_type->span);
  }
  if (result.borrowed_record) {
    const auto& names = fn.return_type->lifetimes;
    if (result.borrowed_record->slots.empty() ||
        (!names.empty() && names.size() != result.borrowed_record->arity)) return contract;
    for (const auto& slot : result.borrowed_record->slots)
      outputs.push_back(names.empty() ? std::string{} : names.at(slot.lifetime));
  }
  std::unordered_set<std::string> used(outputs.begin(), outputs.end());
  for (const auto& name : fn.lifetimes) {
    if (!inputs.contains(name) && !used.contains(name))
      error("NBL-T163", "lifetime has no ref input: '" + name, fn.span);
  }
  // Cache by lifetime rather than by field. Keep parameter indices in
  // declaration order for the escape pass, including for permuted results.
  std::unordered_map<std::string, std::size_t> groups;
  std::vector<bool> suppliers(params.size());
  // Limit fan-out across independent result groups. Repeated result
  // fields with the same lifetime share one group and one traversal.
  constexpr std::size_t max_sources = 65536;
  std::size_t total = 0;
  const auto key = [](const LoanSource& s) { return std::tie(s.parameter, s.path); };
  for (const auto& name : outputs) {
    const auto [it, fresh] = groups.emplace(name, groups.size());
    contract.output_groups.push_back(it->second);
    if (!fresh) continue;
    auto& sources = contract.groups.emplace_back();
    if (name.empty()) {
      if (references.size() != 1 || fn.params[references.front()].type.lifetimes.size() > 1) {
        error("NBL-T164", "a ref result needs one unambiguous ref input or a named lifetime", fn.span);
        continue;
      }
      sources.push_back({references.front(), {}});
      if (contract.bounded.empty()) contract.bounded = references;
    } else {
      for (const auto& parent : relations.sources(name)) {
        if (const auto pos = inputs.find(parent); pos != inputs.end()) {
          total += pos->second.size();
          if (total > max_sources) {
            error("NBL-T184", "borrow contract exceeds 65536 source entries", fn.span);
            return {};
          }
          sources.insert(sources.end(), pos->second.begin(), pos->second.end());
        }
      }
      if (!relations.contains(name) || sources.empty())
        error("NBL-T162", "no ref input supplies return lifetime: '" + name, fn.span);
      std::ranges::sort(sources, {}, key);
    }
    for (const auto& source : sources) suppliers[source.parameter] = true;
  }
  // A callable has a single environment. Overlapping outlives chains
  // must not multiply its live loans at every call site.
  if (contract.closure_result && contract.groups.size() > 1) {
    auto& all = contract.groups.front();
    all.reserve(total);
    for (std::size_t i = 1; i < contract.groups.size(); ++i)
      std::ranges::move(contract.groups[i], std::back_inserter(all));
    std::ranges::sort(all, {}, key);
    const auto duplicates = std::ranges::unique(all, {}, key);
    all.erase(duplicates.begin(), duplicates.end());
    contract.groups.resize(1);
    contract.output_groups = {0};
  }
  for (auto i : references) {
    if (suppliers[i]) contract.result_sources.push_back(i);
  }
  return contract;
}

} // namespace nebula::frontend
