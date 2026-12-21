#pragma once

#include "passes/scoped_values.hpp"
#include "nir/runtime_ops.hpp"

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
    std::vector<VarId> joined;
  };

  const nir::Function& function_;
  const BorrowTargets& functions_;
  const StorageAliases& aliases_;
  std::vector<frontend::Diagnostic>& diagnostics_;
  LoanSources sources_;
  ScopedValues scoped_;

  void collect(const nir::Cfg& cfg, const nir::CfgNode& node, Point& point, const auto& retained) {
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
      scoped_.access(cfg, node, write->var, stmt.span, false);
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
    std::unordered_set<const Expr*> awaited;
    std::unordered_set<const Expr*> callbacks;
    std::unordered_set<const Expr*> references;
    if (binding && binding->is_ref && !binding->shared) writes.insert(binding->value.get());
    nir::visit_statement_parts(stmt, [&](const Expr& expr) {
      nir::walk_expr(expr, [&](const Expr& e, const auto& part) {
        using N = std::decay_t<decltype(part)>;
        const bool closure_return = function_.borrows.closure_result && &e == &expr &&
                                    std::holds_alternative<Stmt::Return>(stmt.node);
        const bool named = binding && !binding->is_ref && binding->value.get() == &e;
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
          if (auto place = aliases_.place(e)) {
            const bool handle = frontend::is_async_handle(e.ty);
            const bool by_ref = handle && references.contains(&e);
            scoped_.access(cfg, node, place->base_var, e.span, awaited.contains(&e),
                           callbacks.contains(&e) || closure_return, handle ? &*place : nullptr, by_ref);
            access(std::move(*place), e.span, (handle && !by_ref) || writes.contains(&e));
          }
        } else if constexpr (std::is_same_v<N, Expr::Await>) {
          point.suspension = e.span;
          awaited.insert(part.inner.get());
        } else if constexpr (std::is_same_v<N, Expr::Closure>) {
          if (!part.scoped()) return;
          if (!named && !closure_return)
            lifetime_error(diagnostics_, "NBL-T186", "bind a borrowing closure to a local name",
                           e.span, stmt.span);
          for (std::size_t i = 0; i < part.captures.size(); ++i) {
            if (!is_capture_loan(part.mode(i))) continue;
            const auto* operand = part.captures[i].get();
            permitted.insert(operand);
            if (part.mode(i) == frontend::CaptureMode::Exclusive) writes.insert(operand);
          }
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
          if (callee && callee->borrows.closure_result && !named && !closure_return)
            lifetime_error(diagnostics_, "NBL-T186", "a borrowed factory result needs a local binding or declared lifetime",
                           e.span, stmt.span);
          if (part.kind == nir::CallKind::Indirect && scoped_.contains(part.callee_var))
            access({part.callee_var, {part.callee, std::nullopt}}, e.span, false);
          if (nir::is_scoped_join(part)) {
            // Distinct local handles keep both source sets live at this
            // statement. HandleFlow enforces one consume along each path.
            if (!awaited.contains(&e) || part.args.size() != 2 ||
                !std::ranges::all_of(part.args, [](const auto& arg) {
                  return std::holds_alternative<Expr::VarRef>(arg->node);
                })) {
              lifetime_error(diagnostics_, "NBL-T253", "directly await " + part.callee + " on two named futures",
                             e.span, stmt.span);
            } else {
              for (const auto& arg : part.args) {
                if (nir::is_direct_std_call(part, "task", "join_threaded"))
                  scoped_.check_worker(cfg, *arg, e.span);
                awaited.insert(arg.get());
              }
            }
          }
          const bool scoped_call = scoped_.is_async_call(part);
          if (scoped_call && !awaited.contains(&e) && !named) {
            lifetime_error(diagnostics_, "NBL-T187", "await this borrowed future or bind it locally",
                           e.span, stmt.span);
          }
          for (std::size_t i = 0; i < part.args_ref.size(); ++i) {
            const auto& arg = *part.args.at(i);
            if (!part.args_ref[i]) {
              if (arg.ty.kind == frontend::Ty::Kind::Callable && callee && functions_.calls_only(*callee, i))
                callbacks.insert(&arg);
              continue;
            }
            if (frontend::is_async_handle(arg.ty)) references.insert(&arg);
            if (!callee || !callee->borrows.reads(i)) writes.insert(&arg);
            if (arg.ty.borrowed_record && callee && i < callee->params.size() &&
                callee->params[i].ty.borrowed_record && callee->params[i].is_ref &&
                aliases_.place(arg)) permitted.insert(&arg);
            const auto place = aliases_.place(arg);
            if (place && scoped_call && awaited.contains(&e))
              point.joined.push_back(place->base_var);
            if (!place || !sources_.slots(place->base_var) || !retained(part, i)) continue;
            lifetime_error(diagnostics_, "NBL-T167", "callee may retain a local ref", arg.span, e.span);
          }
        }
      });
    }, [](const nir::Block&) {});
  }

  void check_slot(const nir::Cfg& cfg, const nir::CfgNode& start, const Stmt::Let& binding, LoanSlot& slot,
                  const std::vector<Point>& points, std::vector<const LoanSlot*>& visited) {
    auto& work = slot.uses;
    std::optional<LoanPlaces> protected_places;
    const bool scoped = scoped_.contains(binding.var);
    std::vector<NodeId> suspensions;
    while (!work.empty()) {
      const auto id = work.back();
      work.pop_back();
      if (id == start.id || visited[id] == &slot) continue;
      visited[id] = &slot;
      const auto& point = points[id];
      if (point.suspension && !scoped) suspensions.push_back(id);
      for (const auto& use : point.accesses) {
        if (use.place.base_var == binding.var || (slot.shared && !use.exclusive)) continue;
        if (!protected_places)
          protected_places = slot.binding_only ? *slot.sources : sources_.expand(*slot.sources);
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
    if (suspensions.empty() || sources_.bounded_across_suspend(slot, binding.shared)) return;
    for (auto id : suspensions) {
      // An immediately awaited contract may use a local reference for
      // the last time. A successor or loop edge keeping it live is a
      // distinct borrow across suspension and needs its own proof.
      const auto& point = points[id];
      const auto& next = cfg.nodes[id].succ;
      if (std::ranges::find(point.joined, binding.var) != point.joined.end() &&
          std::ranges::none_of(next, [&](NodeId succ) { return visited[succ] == &slot; })) continue;
      lifetime_error(diagnostics_, "NBL-T168", "local ref is live across await: " + binding.name,
                     *point.suspension, start.stmt->span);
    }
  }

public:
  LocalLoans(const nir::Function& function, const BorrowTargets& functions, const StorageAliases& aliases,
             std::vector<frontend::Diagnostic>& diagnostics)
      : function_(function), functions_(functions), aliases_(aliases), diagnostics_(diagnostics),
        sources_(function, functions, aliases, diagnostics),
        scoped_(functions, aliases, sources_, diagnostics) {}

  void check(const auto& retained) {
    const auto cfg = nir::build_cfg(function_);
    std::vector<Point> points(cfg.nodes.size());
    for (const auto& node : cfg.nodes) {
      for (auto next : node.succ) points[next].predecessors.push_back(node.id);
      if (!node.stmt) continue;
      const auto& stmt = *node.stmt;
      const auto* let = std::get_if<Stmt::Let>(&stmt.node);
      if (let) {
        if (let->is_ref || let->ty.borrowed_record) sources_.declare(node, *let);
        else {
          sources_.owned_value(let->var, let->ty);
          scoped_.declare(node, *let);
        }
      }
      if (const auto* ret = std::get_if<Stmt::Return>(&stmt.node);
          ret && ret->value && function_.borrows.returns_loan()) scoped_.check_return(function_, *ret->value);
      auto& point = points[node.id];
      collect(cfg, node, point, retained);
      if (let && point.suspension && sources_.slots(let->var))
        lifetime_error(diagnostics_, "NBL-T168", "borrow initializer may suspend: " + let->name,
                       *point.suspension, stmt.span);
    }
    scoped_.check_consumption(cfg);
    // One reverse reachability walk per used leaf, stopping at its
    // declaration. Shared loans coexist with reads but exclude writes.
    std::vector<const LoanSlot*> visited(points.size());
    for (const auto& node : cfg.nodes) {
      if (!node.stmt) continue;
      const auto* let = std::get_if<Stmt::Let>(&node.stmt->node);
      if (!let) continue;
      if (auto* slots = sources_.slots(let->var))
        for (auto& slot : *slots) check_slot(cfg, node, *let, slot, points, visited);
    }
  }
};

} // namespace nebula::passes::detail
