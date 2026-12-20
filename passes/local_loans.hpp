#pragma once

#include "passes/storage_aliases.hpp"
#include "frontend/diagnostic.hpp"
#include "nir/cfg.hpp"
#include "nir/visit.hpp"

#include <algorithm>
#include <cstddef>
#include <functional>
#include <map>
#include <optional>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace nebula::passes::detail {

inline void lifetime_error(std::vector<frontend::Diagnostic>& diagnostics, std::string code,
                           std::string message, frontend::Span use, frontend::Span origin) {
  frontend::Diagnostic d;
  d.code = std::move(code);
  d.severity = frontend::Severity::Error;
  d.risk = frontend::DiagnosticRisk::High;
  d.category = "typecheck";
  d.message = std::move(message);
  d.span = use;
  d.related_spans = {origin, use};
  diagnostics.push_back(std::move(d));
}

// Each local ref has a single declaration. Assignment writes through the
// reference and never changes its target. A reborrow protects both the
// intermediate binding and its original place.
class LocalLoans {
  using VarId = nir::VarId;
  using NodeId = nir::NodeId;
  using Expr = nir::Expr;
  using Stmt = nir::Stmt;
  using Places = std::vector<BorrowPlace>;
  using Functions = std::unordered_map<std::string, const nir::Function*>;

  struct Loan {
    NodeId start;
    Places sources;
    std::vector<NodeId> uses;
  };
  struct Access {
    BorrowPlace place;
    frontend::Span span;
  };
  struct Point {
    std::vector<NodeId> predecessors;
    std::vector<Access> accesses;
    std::optional<frontend::Span> suspension;
  };

  const nir::Function& function_;
  const Functions& functions_;
  const StorageAliases& aliases_;
  std::vector<frontend::Diagnostic>& diagnostics_;
  std::unordered_map<VarId, Loan> loans_;

  Places sources(const Expr& value) const {
    if (auto place = aliases_.place(value)) return {std::move(*place)};
    const auto* call = std::get_if<Expr::Call>(&value.node);
    if (!call || call->kind != nir::CallKind::Direct) return {};
    const auto found = functions_.find(nir::call_target_identity(*call));
    if (found == functions_.end()) return {};
    Places result;
    for (auto index : found->second->borrows.result_sources) {
      auto place = aliases_.place(*call->args.at(index));
      if (!place) return {};
      // A callee may return any field of the named input. Keep that
      // whole input protected when the caller subsequently reborrows.
      place->exact = false;
      result.push_back(std::move(*place));
    }
    return result;
  }

  void declare(const nir::CfgNode& node, const Stmt::Let& binding) {
    Loan loan{node.id, sources(*binding.value), {}};
    if (loan.sources.empty()) {
      lifetime_error(diagnostics_, "NBL-T165", "let ref requires a place or a borrowed result",
                     binding.value->span, node.stmt->span);
      return;
    }
    loans_.emplace(binding.var, std::move(loan));
  }

  // Keep direct edges only. Eagerly copying each ancestor into every new
  // loan uses quadratic space for repeated reborrows. Resolve the chain
  // only for a return or a competing access, one live loan at a time.
  Places expand(const Places& direct) const {
    Places result;
    std::map<VarId, BorrowPlace, std::greater<>> parents;
    const auto add = [&](const BorrowPlace& place) {
      if (!loans_.contains(place.base_var)) {
        result.push_back(place);
        return;
      }
      auto [it, inserted] = parents.emplace(place.base_var, place);
      if (!inserted) {
        auto& prior = it->second;
        if (prior.path.field != place.path.field) prior.path.field.reset();
        prior.exact = false;
      }
    };
    for (const auto& place : direct) add(place);
    // Binding IDs increase at declaration. Every parent is older than
    // its child, so convergent paths meet before their parent is visited.
    while (!parents.empty()) {
      auto current = parents.extract(parents.begin());
      const auto& child = current.mapped();
      for (auto ancestor : loans_.at(child.base_var).sources) {
        if (ancestor.exact && child.path.field) {
          auto& field = ancestor.path.field;
          field = field ? *field + "." + *child.path.field : child.path.field;
        }
        ancestor.exact &= child.exact;
        add(ancestor);
      }
      result.push_back(std::move(current.mapped()));
    }
    return result;
  }

  void check_return(const Expr& value) {
    const auto origins = expand(sources(value));
    const auto valid = [&](const BorrowPlace& source) {
      return std::ranges::any_of(function_.borrows.result_sources, [&](std::size_t index) {
        return function_.params.at(index).var == source.base_var;
      });
    };
    for (const auto& source : origins) {
      if (loans_.contains(source.base_var) || valid(source)) continue;
      lifetime_error(diagnostics_, "NBL-T166", "ref result outlives its source: " + source.path.describe(),
                     value.span, function_.span);
      return;
    }
    if (origins.empty()) {
      lifetime_error(diagnostics_, "NBL-T166", "ref result must originate in the declared input lifetime",
                     value.span, function_.span);
    }
  }

  void collect(const nir::CfgNode& node, Point& point, const auto& retained) {
    const auto& stmt = *node.stmt;
    const auto access = [&](BorrowPlace place, const frontend::Span& span) {
      auto loan = loans_.find(place.base_var);
      if (loan != loans_.end()) loan->second.uses.push_back(node.id);
      point.accesses.push_back({std::move(place), span});
    };
    if (const auto* write = std::get_if<Stmt::AssignVar>(&stmt.node)) {
      access(aliases_.write(stmt, {write->var, {write->name, std::nullopt}}), stmt.span);
    } else if (const auto* write = std::get_if<Stmt::AssignField>(&stmt.node)) {
      access(aliases_.write(stmt, {write->base_var, {write->base_name, write->field}}), stmt.span);
    }
    nir::visit_statement_parts(stmt, [&](const Expr& expr) {
      nir::walk_expr(expr, [&](const Expr& e, const auto& part) {
        using N = std::decay_t<decltype(part)>;
        if constexpr (std::is_same_v<N, Expr::VarRef> || std::is_same_v<N, Expr::FieldRef>) {
          if (auto place = aliases_.place(e)) access(std::move(*place), e.span);
        } else if constexpr (std::is_same_v<N, Expr::Await>) {
          point.suspension = e.span;
        } else if constexpr (std::is_same_v<N, Expr::Call>) {
          for (std::size_t i = 0; i < part.args_ref.size(); ++i) {
            if (!part.args_ref[i]) continue;
            const auto place = aliases_.place(*part.args.at(i));
            if (!place || !loans_.contains(place->base_var) || !retained(part, i)) continue;
            lifetime_error(diagnostics_, "NBL-T167", "callee may retain a local ref",
                           part.args[i]->span, e.span);
          }
        }
      });
    }, [](const nir::Block&) {});
  }

public:
  LocalLoans(const nir::Function& function, const Functions& functions, const StorageAliases& aliases,
             std::vector<frontend::Diagnostic>& diagnostics)
      : function_(function), functions_(functions), aliases_(aliases), diagnostics_(diagnostics) {}

  void check(const auto& retained) {
    const auto cfg = nir::build_cfg(function_);
    std::vector<Point> points(cfg.nodes.size());
    for (const auto& node : cfg.nodes) {
      for (auto next : node.succ) points[next].predecessors.push_back(node.id);
      if (!node.stmt) continue;
      const auto& stmt = *node.stmt;
      if (const auto* let = std::get_if<Stmt::Let>(&stmt.node); let && let->is_ref) declare(node, *let);
      if (const auto* ret = std::get_if<Stmt::Return>(&stmt.node);
          ret && ret->value && function_.borrows.returns_ref()) check_return(*ret->value);
      collect(node, points[node.id], retained);
    }

    // Walk backwards from actual uses, stopping at the defining statement.
    // This keeps loop back-edges live without extending a borrow into a
    // sibling branch that cannot reach another use.
    std::vector<VarId> visited(points.size());
    for (const auto& node : cfg.nodes) {
      if (!node.stmt) continue;
      const auto* let = std::get_if<Stmt::Let>(&node.stmt->node);
      if (!let || !let->is_ref || !loans_.contains(let->var)) continue;
      auto& loan = loans_.at(let->var);
      auto& work = loan.uses;
      std::optional<Places> protected_places;
      while (!work.empty()) {
        const auto id = work.back();
        work.pop_back();
        if (id == loan.start || visited[id] == let->var) continue;
        visited[id] = let->var;
        const auto& point = points[id];
        if (point.suspension) {
          lifetime_error(diagnostics_, "NBL-T168", "local ref is live across await: " + let->name,
                         *point.suspension, node.stmt->span);
        }
        for (const auto& use : point.accesses) {
          if (use.place.base_var == let->var) continue;
          if (!protected_places) protected_places = expand(loan.sources);
          if (!std::ranges::any_of(*protected_places, [&](const auto& p) {
                return p.overlaps(use.place);
              })) continue;
          lifetime_error(diagnostics_, "NBL-T169",
                         "access to " + use.place.path.describe() + " overlaps live ref " + let->name,
                         use.span, node.stmt->span);
          break;
        }
        work.insert(work.end(), point.predecessors.begin(), point.predecessors.end());
      }
    }
  }
};

} // namespace nebula::passes::detail
