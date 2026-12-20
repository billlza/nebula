#pragma once

#include "frontend/types.hpp"

#include <algorithm>
#include <functional>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace nebula::frontend {

inline void collect_struct_refs_from_ty(const Ty& ty, std::vector<QualifiedName>& out) {
  if (ty.kind == Ty::Kind::Struct && ty.qualified_name.has_value()) {
    out.push_back(*ty.qualified_name);
  }
  for (const auto& arg : ty.type_args) collect_struct_refs_from_ty(arg, out);
}

inline void check_struct_cycles(const auto& structs, const auto& error) {
  std::unordered_map<QualifiedName, std::vector<QualifiedName>, QualifiedNameHash> edges;
  edges.reserve(structs.size());
  for (const auto& [name, info] : structs) {
    auto& dst = edges[name];
    for (const auto& f : info.fields) {
      std::vector<QualifiedName> refs;
      collect_struct_refs_from_ty(f.ty, refs);
      for (const auto& r : refs) {
        if (structs.find(r) != structs.end()) dst.push_back(r);
      }
    }
  }

  std::unordered_map<QualifiedName, int, QualifiedNameHash> state;
  state.reserve(structs.size());
  std::vector<QualifiedName> stack;
  std::unordered_set<QualifiedName, QualifiedNameHash> reported;

  std::function<void(const QualifiedName&)> dfs = [&](const QualifiedName& u) {
    state[u] = 1;
    stack.push_back(u);
    for (const auto& v : edges[u]) {
      if (state[v] == 0) {
        dfs(v);
        continue;
      }
      if (state[v] == 1) {
        auto it = std::find(stack.begin(), stack.end(), v);
        for (; it != stack.end(); ++it) {
          if (!reported.insert(*it).second) continue;
          auto sit = structs.find(*it);
          if (sit == structs.end()) continue;
          error(*it, sit->second.span);
        }
      }
    }
    stack.pop_back();
    state[u] = 2;
  };

  for (const auto& [name, _] : structs) {
    if (state[name] == 0) dfs(name);
  }
}

} // namespace nebula::frontend
