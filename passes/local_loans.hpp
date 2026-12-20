#pragma once

#include "passes/loan_sources.hpp"

#include <algorithm>
#include <optional>
#include <type_traits>
#include <unordered_set>
#include <variant>
#include <vector>

namespace nebula::passes::detail {

class LocalLoans {
  using VarId = nir::VarId;
  using NodeId = nir::NodeId;
  using Expr = nir::Expr;
  using Stmt = nir::Stmt;
  struct Access {
    BorrowPlace place;
    frontend::Span span;
    bool exclusive;
  };
  struct Point {
    std::vector<NodeId> predecessors;
    std::vector<Access> accesses;
    std::optional<frontend::Span> suspension;
  };

  const nir::Function& function_;
  const BorrowTargets& functions_;
  const StorageAliases& aliases_;
  std::vector<frontend::Diagnostic>& diagnostics_;
  LoanSources sources_;

  void collect(const nir::CfgNode& node, Point& point, const auto& retained) {
    const auto& stmt = *node.stmt;
    const auto access = [&](BorrowPlace place, const frontend::Span& span, bool exclusive) {
      if (exclusive && sources_.read_only(place))
        lifetime_error(diagnostics_, "NBL-T181", "shared loan is read-only: " + place.path.describe(),
                       span, stmt.span);
      if (auto* slots = sources_.slots(place.base_var)) {
        for (auto& slot : *slots) {
          if (touches(slot, place)) slot.uses.push_back(node.id);
        }
      }
      point.accesses.push_back({std::move(place), span, exclusive});
    };
    if (const auto* write = std::get_if<Stmt::AssignVar>(&stmt.node)) {
      access(aliases_.write(stmt, {write->var, {write->name, std::nullopt}}), stmt.span, true);
    } else if (const auto* write = std::get_if<Stmt::AssignField>(&stmt.node)) {
      access(aliases_.write(stmt, {write->base_var, {write->base_name, write->field}}), stmt.span, true);
    }

    const auto* binding = std::get_if<Stmt::Let>(&stmt.node);
    const bool returning = std::holds_alternative<Stmt::Return>(stmt.node) && function_.borrows.record_result;
    // The walk is pre-order. Mark the exact argument node, so unrelated
    // siblings keep their own access mode and cannot inherit a permission.
    std::unordered_set<const Expr*> writes;
    std::unordered_set<const Expr*> permitted;
    if (binding && binding->is_ref && !binding->shared) writes.insert(binding->value.get());
    nir::visit_statement_parts(stmt, [&](const Expr& expr) {
      nir::walk_expr(expr, [&](const Expr& e, const auto& part) {
        using N = std::decay_t<decltype(part)>;
        if (e.ty.borrowed_record) {
          const bool create = std::is_same_v<N, Expr::Construct> || std::is_same_v<N, Expr::Call>;
          const bool root = &expr == &e;
          const bool initializer = binding && !binding->is_ref && create;
          const bool view = binding && binding->shared && aliases_.place(e);
          if (!(root && (returning || initializer || view)) && !permitted.contains(&e))
            lifetime_error(diagnostics_, "NBL-T178", "cannot copy, rebind or erase a borrowed record",
                           e.span, stmt.span);
        }
        if constexpr (std::is_same_v<N, Expr::VarRef> || std::is_same_v<N, Expr::FieldRef>) {
          if (auto place = aliases_.place(e)) access(std::move(*place), e.span, writes.contains(&e));
        } else if constexpr (std::is_same_v<N, Expr::Await>) {
          point.suspension = e.span;
        } else if constexpr (std::is_same_v<N, Expr::Construct>) {
          const auto* layout = e.ty.borrowed_record.get();
          if (!layout) return;
          for (std::size_t i = 0; i < part.args.size(); ++i) {
            const auto& arg = *part.args[i];
            if (layout->mutable_field(i)) writes.insert(&arg);
            if (!arg.ty.borrowed_record) continue;
            const bool rooted = aliases_.place(arg).has_value();
            const bool created = std::holds_alternative<Expr::Construct>(arg.node) ||
                                 std::holds_alternative<Expr::Call>(arg.node);
            if (layout->by_ref.at(i) ? rooted : created) permitted.insert(&arg);
          }
        } else if constexpr (std::is_same_v<N, Expr::Call>) {
          const auto* callee = functions_.resolve(part);
          for (std::size_t i = 0; i < part.args_ref.size(); ++i) {
            if (!part.args_ref[i]) continue;
            const auto& arg = *part.args.at(i);
            if (!callee || !callee->borrows.reads(i)) writes.insert(&arg);
            if (arg.ty.borrowed_record && callee && i < callee->params.size() &&
                callee->params[i].ty.borrowed_record && callee->params[i].is_ref &&
                aliases_.place(arg)) permitted.insert(&arg);
            const auto place = aliases_.place(arg);
            if (!place || !sources_.slots(place->base_var) || !retained(part, i)) continue;
            lifetime_error(diagnostics_, "NBL-T167", "callee may retain a local ref", arg.span, e.span);
          }
        }
      });
    }, [](const nir::Block&) {});
  }

  void check_slot(const nir::CfgNode& start, const Stmt::Let& binding, LoanSlot& slot,
                  const std::vector<Point>& points, std::vector<const LoanSlot*>& visited) {
    auto& work = slot.uses;
    std::optional<LoanPlaces> protected_places;
    while (!work.empty()) {
      const auto id = work.back();
      work.pop_back();
      if (id == start.id || visited[id] == &slot) continue;
      visited[id] = &slot;
      const auto& point = points[id];
      if (point.suspension) {
        lifetime_error(diagnostics_, "NBL-T168", "local ref is live across await: " + binding.name,
                       *point.suspension, start.stmt->span);
      }
      for (const auto& use : point.accesses) {
        if (use.place.base_var == binding.var || (slot.shared && !use.exclusive)) continue;
        if (!protected_places) protected_places = sources_.expand(*slot.sources);
        if (!std::ranges::any_of(*protected_places, [&](const auto& p) {
              return p.overlaps(use.place);
            })) continue;
        const auto label = slot.path.empty() ? binding.name : binding.name + "." + slot.path;
        lifetime_error(diagnostics_, "NBL-T169",
                       "access to " + use.place.path.describe() + " overlaps live ref " + label,
                       use.span, start.stmt->span);
        break;
      }
      work.insert(work.end(), point.predecessors.begin(), point.predecessors.end());
    }
  }

public:
  LocalLoans(const nir::Function& function, const BorrowTargets& functions, const StorageAliases& aliases,
             std::vector<frontend::Diagnostic>& diagnostics)
      : function_(function), functions_(functions), aliases_(aliases), diagnostics_(diagnostics),
        sources_(function, functions, aliases, diagnostics) {}

  void check(const auto& retained) {
    const auto cfg = nir::build_cfg(function_);
    std::vector<Point> points(cfg.nodes.size());
    for (const auto& node : cfg.nodes) {
      for (auto next : node.succ) points[next].predecessors.push_back(node.id);
      if (!node.stmt) continue;
      const auto& stmt = *node.stmt;
      const auto* let = std::get_if<Stmt::Let>(&stmt.node);
      if (let && (let->is_ref || let->ty.borrowed_record)) sources_.declare(node, *let);
      if (const auto* ret = std::get_if<Stmt::Return>(&stmt.node);
          ret && ret->value && function_.borrows.returns_loan()) sources_.check_return(*ret->value);
      auto& point = points[node.id];
      collect(node, point, retained);
      if (let && point.suspension && sources_.slots(let->var))
        lifetime_error(diagnostics_, "NBL-T168", "borrow initializer may suspend: " + let->name,
                       *point.suspension, stmt.span);
    }
    // One reverse reachability walk per used leaf, stopping at its
    // declaration. Shared loans coexist with reads but exclude writes.
    std::vector<const LoanSlot*> visited(points.size());
    for (const auto& node : cfg.nodes) {
      if (!node.stmt) continue;
      const auto* let = std::get_if<Stmt::Let>(&node.stmt->node);
      if (!let) continue;
      if (auto* slots = sources_.slots(let->var))
        for (auto& slot : *slots) check_slot(node, *let, slot, points, visited);
    }
  }
};

} // namespace nebula::passes::detail
