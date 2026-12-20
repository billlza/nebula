#pragma once

#include "passes/loan_sources.hpp"

#include <algorithm>
#include <string>
#include <unordered_map>
#include <variant>
#include <vector>

namespace nebula::passes::detail {

// A consume invalidates just that field until a fresh definition. Two
// handles denoting the same allocation must observe the same consume.
class HandleFlow {
  using VarId = nir::VarId;
  using NodeId = nir::NodeId;
  using Stmt = nir::Stmt;
  using Root = std::variant<VarId, const Stmt *>;
  struct Events {
    std::vector<NodeId> consumes;
    std::vector<NodeId> observations;
    std::vector<NodeId> definitions;
  };
  using Fields = std::unordered_map<std::string, Events>;
  std::unordered_map<Root, Fields> events_;

  void define(const Root &root, NodeId node, std::string_view field = {}) {
    const auto found = events_.find(root);
    if (found == events_.end())
      return;
    for (auto &[path, events] : found->second) {
      if (contains_path(field, path))
        events.definitions.push_back(node);
    }
  }

  // Record definitions after collecting uses, including definitions on
  // loop re-entry. A write through an uncertain alias is not a definite
  // reset for every possible target.
  void definitions(const nir::Cfg &cfg, const StorageAliases &aliases) {
    for (const auto &node : cfg.nodes) {
      if (!node.stmt)
        continue;
      const auto &stmt = *node.stmt;
      if (const auto *field = std::get_if<Stmt::AssignField>(&stmt.node)) {
        const auto place = aliases.write(stmt, {field->base_var, {field->base_name, field->field}});
        if (!place.sites)
          define(field->base_var, node.id, field->field);
        else if (place.sites->size() == 1)
          define(*place.sites->begin(), node.id, field->field);
      } else if (const auto *var = std::get_if<Stmt::AssignVar>(&stmt.node)) {
        define(var->var, node.id);
        define(&stmt, node.id);
      } else if (const auto *init = std::get_if<Stmt::Let>(&stmt.node)) {
        define(init->var, node.id);
        define(&stmt, node.id);
      }
    }
  }

public:
  void use(const BorrowPlace &place, NodeId node, bool by_ref) {
    auto record = [&](Root root) {
      auto &events = events_[root][place.path.field.value_or("")];
      if (by_ref)
        events.observations.push_back(node);
      else
        events.consumes.push_back(node);
    };
    if (!place.sites)
      record(place.base_var);
    else
      for (auto *site : *place.sites)
        record(site);
  }

  void check(const nir::Cfg &cfg, const StorageAliases &aliases, const auto &scoped,
             std::vector<frontend::Diagnostic> &diagnostics) {
    if (events_.empty())
      return;
    definitions(cfg, aliases);
    const bool loops = std::ranges::any_of(cfg.nodes, [&](const auto &node) {
      return std::ranges::any_of(node.succ,
                                 [&](auto next) { return next != cfg.exit && next <= node.id; });
    });
    // Reuse dense marks across paths. In straight-line code each
    // syntactically unique move needs no further graph traversal.
    struct Marks {
      const Events *seen{}, *reset{}, *used{};
    };
    std::vector<Marks> marks(cfg.nodes.size());
    struct Path {
      NodeId node;
      NodeId first;
    };
    std::vector<Path> pending;
    for (const auto &[root, fields] : events_) {
      for (const auto &[field, events] : fields) {
        if (events.consumes.empty() ||
            (!loops && events.consumes.size() == 1 && events.observations.empty()))
          continue;
        pending.clear();
        for (auto node : events.observations)
          marks[node].used = &events;
        for (auto node : events.definitions)
          marks[node].reset = &events;
        for (auto use : events.consumes) {
          if (marks[use].used == &events)
            pending.push_back({use, use});
          marks[use].used = &events;
          if (marks[use].reset == &events)
            continue;
          for (auto next : cfg.nodes[use].succ)
            pending.push_back({next, use});
        }
        while (!pending.empty()) {
          const auto [pos, first] = pending.back();
          pending.pop_back();
          auto &state = marks[pos];
          if (state.seen == &events)
            continue;
          state.seen = &events;
          if (state.used == &events) {
            const auto *id = std::get_if<VarId>(&root);
            const bool borrowed = id && scoped(*id);
            const auto name = field.empty() ? "async handle" : "async field " + field;
            lifetime_error(diagnostics, borrowed ? "NBL-T188" : "NBL-T189",
                           borrowed ? "borrowed future may already have been awaited"
                                    : name + " may already have been moved or awaited",
                           cfg.nodes[pos].stmt->span, cfg.nodes[first].stmt->span);
            break;
          }
          if (state.reset == &events)
            continue;
          for (auto next : cfg.nodes[pos].succ)
            pending.push_back({next, first});
        }
      }
    }
  }
};

} // namespace nebula::passes::detail
