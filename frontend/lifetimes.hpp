#pragma once

#include "frontend/ast.hpp"
#include "frontend/borrow_contract.hpp"
#include "frontend/builtin_types.hpp"

#include <algorithm>
#include <string>
#include <unordered_set>

namespace nebula::frontend {

inline BorrowContract resolve_lifetimes(const Function& fn, const Ty& result, const auto& error) {
  BorrowContract contract;
  if (fn.lifetimes.empty() && !fn.returns_ref &&
      std::ranges::none_of(fn.params, [](const auto& p) { return !p.lifetime.empty(); })) {
    return contract;
  }
  if (fn.is_async || fn.is_extern || fn.name.empty() || fn.name == "main" ||
      !fn.annotations.empty() || !fn.constraints.empty()) {
    error("NBL-T160", "borrow contracts require an ordinary named synchronous function", fn.span);
    return contract;
  }
  std::unordered_set<std::string> names;
  for (const auto& name : fn.lifetimes) {
    if (!names.insert(name).second) error("NBL-T161", "duplicate lifetime: '" + name, fn.span);
  }
  std::unordered_set<std::string> used;
  std::vector<std::size_t> inputs;
  for (std::size_t i = 0; i < fn.params.size(); ++i) {
    const auto& p = fn.params[i];
    if (!p.is_ref) continue;
    inputs.push_back(i);
    if (p.lifetime.empty()) continue;
    if (!names.contains(p.lifetime)) {
      error("NBL-T162", "undeclared input lifetime: '" + p.lifetime, p.span);
    }
    used.insert(p.lifetime);
    contract.bounded.push_back(i);
    if (fn.returns_ref && p.lifetime == fn.result_lifetime) contract.result_sources.push_back(i);
  }
  for (const auto& name : fn.lifetimes) {
    if (!used.contains(name)) error("NBL-T163", "lifetime has no ref input: '" + name, fn.span);
  }
  if (!fn.returns_ref) return contract;
  if (result.kind == Ty::Kind::Void || result.kind == Ty::Kind::Callable ||
      is_task_ty(result) || is_future_ty(result)) {
    error("NBL-T160", "this result type cannot be borrowed", fn.span);
  }
  if (fn.result_lifetime.empty()) {
    if (inputs.size() != 1) {
      error("NBL-T164", "a ref result needs one unambiguous ref input or a named lifetime", fn.span);
    } else {
      contract.result_sources = inputs;
      if (contract.bounded.empty()) contract.bounded = inputs;
    }
  } else if (contract.result_sources.empty()) {
    error("NBL-T162", "no ref input supplies return lifetime: '" + fn.result_lifetime, fn.span);
  }
  return contract;
}

} // namespace nebula::frontend
