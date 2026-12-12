#pragma once

#include "nir/cfg.hpp"

#include <deque>
#include <optional>
#include <utility>
#include <vector>

namespace nebula::passes::detail {

// Only a branch or a join needs a snapshot. Along a straight-line segment
// the next statement has exactly one incoming edge and can reuse the state.
// The CFG entry has no predecessors, so every reachable cycle crosses a join.
template <typename Env, typename Transfer, typename Join>
void solve_forward(const nir::Cfg &cfg, Env entry, Transfer transfer, Join join) {
  std::vector<std::size_t> predecessors(cfg.nodes.size());
  for (const auto &node : cfg.nodes) {
    for (auto id : node.succ)
      ++predecessors[id];
  }

  // An empty environment can be reachable. A missing snapshot means that
  // no predecessor has yet reached this segment.
  std::vector<std::optional<Env>> inputs(cfg.nodes.size());
  inputs[cfg.entry].emplace(std::move(entry));
  std::deque<nir::NodeId> pending{cfg.entry};
  while (!pending.empty()) {
    auto id = pending.front();
    pending.pop_front();
    Env state = *inputs[id];
    for (;;) {
      const auto &node = cfg.nodes[id];
      if (node.stmt)
        transfer(*node.stmt, state);
      if (node.succ.size() == 1 && predecessors[node.succ.front()] == 1) {
        id = node.succ.front();
        continue;
      }
      for (auto next : node.succ) {
        auto &input = inputs[next];
        if (!input) {
          input.emplace(state);
        } else if (!join(*input, state)) {
          continue;
        }
        pending.push_back(next);
      }
      break;
    }
  }
}

} // namespace nebula::passes::detail
