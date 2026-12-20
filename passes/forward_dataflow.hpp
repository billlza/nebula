#pragma once

#include "nir/cfg.hpp"
#include "nir/visit.hpp"

#include <algorithm>
#include <deque>
#include <optional>
#include <unordered_map>
#include <utility>
#include <vector>

namespace nebula::passes::detail {

// Drop a binding only when no following statement can read it. A backward
// edge keeps its entire interval live, including enclosing loops and continue
// edges. Merging overlapping intervals makes the lower bound monotone along
// every non-exit edge, even when a branch skips over another loop.
class RemainingReads {
  std::vector<nir::NodeId> earliest;
  std::unordered_map<nir::VarId, nir::NodeId> last;

public:
  explicit RemainingReads(const nir::Cfg &cfg) : earliest(cfg.nodes.size()) {
    for (const auto &node : cfg.nodes) {
      for (auto next : node.succ) {
        if (next <= node.id && next != cfg.exit)
          earliest[next] = std::max(earliest[next], node.id);
      }
      if (!node.stmt)
        continue;
      // A field store reads the base handle even when no later expression
      // reads that binding. Keep it across a join for storage alias checks.
      if (const auto* store = std::get_if<nir::Stmt::AssignField>(&node.stmt->node))
        last.insert_or_assign(store->base_var, node.id);
      nir::visit_statement_parts(
        *node.stmt,
        [&](const nir::Expr &expr) {
          nir::visit_expr_vars(expr, [&](nir::VarId var) { last.insert_or_assign(var, node.id); });
        },
        [](const nir::Block &) {});
    }
    // Replace each interval's end with the start of its merged interval.
    nir::NodeId first = 0, through = 0;
    for (nir::NodeId id = 0; id < earliest.size(); ++id) {
      if (id > through)
        first = id;
      through = std::max(through, earliest[id]);
      earliest[id] = first;
    }
  }

  bool may_read(nir::NodeId id, nir::VarId var) const {
    auto it = last.find(var);
    return it != last.end() && it->second >= earliest[id];
  }
};

// Follow edges rather than storage order: a return can leave unreachable statements
// in the graph. Check the entire reachable path before performing any transfers.
inline bool has_linear_path(const nir::Cfg &cfg) {
  for (auto id = cfg.entry; id != cfg.exit;) {
    const auto &next = cfg.nodes[id].succ;
    if (next.size() != 1 || (next.front() <= id && next.front() != cfg.exit))
      return false;
    id = next.front();
  }
  return true;
}

// Only a branch or a join needs a snapshot. Along a straight-line segment
// the next statement has exactly one incoming edge and can reuse the state.
// The CFG entry has no predecessors, so every reachable cycle crosses a join.
template <typename Env, typename Transfer, typename Join>
void solve_forward(const nir::Cfg &cfg, Env entry, Transfer transfer, Join join) {
  if (has_linear_path(cfg)) {
    for (auto id = cfg.entry; id != cfg.exit; id = cfg.nodes[id].succ.front()) {
      if (const auto *stmt = cfg.nodes[id].stmt)
        transfer(*stmt, entry);
    }
    return;
  }

  std::vector<std::size_t> predecessors(cfg.nodes.size());
  for (const auto &node : cfg.nodes) {
    for (auto id : node.succ)
      ++predecessors[id];
  }

  // An empty environment can be reachable. A missing snapshot means that
  // no predecessor has yet reached this segment.
  std::vector<std::optional<Env>> inputs(cfg.nodes.size());
  std::optional<RemainingReads> reads;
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
      // Neither pass consumes a final environment. The exit sentinel has
      // no transfer, and keeping all returns there would join unrelated paths.
      if (node.succ.empty() || (node.succ.size() == 1 && node.succ.front() == cfg.exit))
        break;
      if (!state.empty()) {
        if (!reads)
          reads.emplace(cfg);
        std::erase_if(state,
                      [&](const auto &binding) { return !reads->may_read(id, binding.first); });
      }
      for (auto next : node.succ) {
        if (next == cfg.exit)
          continue;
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
