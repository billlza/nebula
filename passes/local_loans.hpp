#pragma once

#include "passes/borrow_targets.hpp"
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

  struct Loan {
    NodeId start;
    Places sources;
    std::vector<NodeId> uses;
    const frontend::BorrowedRecord* record = nullptr;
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
  const BorrowTargets& functions_;
  const StorageAliases& aliases_;
  std::vector<frontend::Diagnostic>& diagnostics_;
  std::unordered_map<VarId, Loan> loans_;

  Places record_sources(const Expr& value, const Expr::Construct& init) const {
    Places result;
    const auto& fields = value.ty.borrowed_record->by_ref;
    for (std::size_t i = 0; i < init.args.size(); ++i) {
      if (!fields.at(i)) continue;
      const auto& arg = *init.args[i];
      auto place = aliases_.place(arg);
      if (!place) {
        lifetime_error(diagnostics_, "NBL-T176", "ref field requires a rooted place",
                       arg.span, value.span);
        return {};
      }
      result.push_back(std::move(*place));
    }
    return result;
  }

  Places sources(const Expr& value) const {
    if (auto place = aliases_.place(value)) return {std::move(*place)};
    if (const auto* init = std::get_if<Expr::Construct>(&value.node);
        init && value.ty.borrowed_record) return record_sources(value, *init);
    const auto* call = std::get_if<Expr::Call>(&value.node);
    const auto* target = call ? functions_.resolve(*call) : nullptr;
    if (!target || !target->borrows.returns_loan()) return {};
    Places result;
    for (auto index : target->borrows.result_sources) {
      auto place = aliases_.place(*call->args.at(index));
      if (!place) return {};
      const auto* field = functions_.projection(*target);
      if (field && !field->empty()) {
        auto& path = place->path.field;
        path = path ? *path + "." + *field : *field;
      }
      // A possible return path is a prefix, not a precise field.
      place->exact = field != nullptr;
      result.push_back(std::move(*place));
    }
    return result;
  }

  void declare(const nir::CfgNode& node, const Stmt::Let& binding) {
    Loan loan{node.id, sources(*binding.value), {}, binding.ty.borrowed_record.get()};
    if (loan.sources.empty()) {
      if (!loan.record) {
        lifetime_error(diagnostics_, "NBL-T165", "let ref requires a place or a borrowed result",
                       binding.value->span, node.stmt->span);
      } else if (std::holds_alternative<Expr::Call>(binding.value->node)) {
        lifetime_error(diagnostics_, "NBL-T178", "callee does not declare a record lifetime",
                       binding.value->span, node.stmt->span);
      }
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
      const auto& loan = loans_.at(child.base_var);
      for (auto ancestor : loan.sources) {
        // The record's field name is not a projection on its backing
        // storage. A factory may also permute inputs with one lifetime.
        if (loan.record) ancestor.exact = false;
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
      const auto loan = loans_.find(source.base_var);
      if (loan != loans_.end()) {
        const auto* record = loan->second.record;
        if (!record || record->owned_fields.empty()) continue;
        // Returning the whole record by value copies its owned fields.
        // Borrowing a local owned field would instead return its address.
        if (source.path.field && !record->owns_projection(*source.path.field)) continue;
        if (!source.path.field && source.exact && function_.borrows.record_result) continue;
      }
      if (valid(source)) continue;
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
    const auto* binding = std::get_if<Stmt::Let>(&stmt.node);
    const bool returning = std::holds_alternative<Stmt::Return>(stmt.node) && function_.borrows.record_result;
    // Only direct record parameters permit a whole-record use. In
    // particular, a generic ref T must not erase a record's lifetime.
    std::vector<const Expr*> permitted;
    nir::visit_statement_parts(stmt, [&](const Expr& expr) {
      nir::walk_expr(expr, [&](const Expr& e, const auto& part) {
        using N = std::decay_t<decltype(part)>;
        if (e.ty.borrowed_record) {
          const bool create = std::is_same_v<N, Expr::Construct> || std::is_same_v<N, Expr::Call>;
          const bool root = &expr == &e;
          const bool argument = std::ranges::find(permitted, &e) != permitted.end();
          const bool initializer = binding && !binding->is_ref && create;
          if (!(root && (returning || initializer)) && !argument)
            lifetime_error(diagnostics_, "NBL-T178", "cannot copy, rebind or erase a borrowed record",
                           e.span, stmt.span);
        }
        if constexpr (std::is_same_v<N, Expr::VarRef> || std::is_same_v<N, Expr::FieldRef>) {
          if (auto place = aliases_.place(e)) access(std::move(*place), e.span);
        } else if constexpr (std::is_same_v<N, Expr::Await>) {
          point.suspension = e.span;
        } else if constexpr (std::is_same_v<N, Expr::Call>) {
          for (std::size_t i = 0; i < part.args_ref.size(); ++i) {
            if (!part.args_ref[i]) continue;
            const auto& arg = *part.args.at(i);
            if (arg.ty.borrowed_record) {
              const auto* callee = functions_.resolve(part);
              if (callee && i < callee->params.size() && callee->params[i].ty.borrowed_record &&
                  callee->params[i].is_ref && std::holds_alternative<Expr::VarRef>(arg.node)) {
                permitted.push_back(&arg);
              }
            }
            const auto place = aliases_.place(arg);
            if (!place || !loans_.contains(place->base_var) || !retained(part, i)) continue;
            lifetime_error(diagnostics_, "NBL-T167", "callee may retain a local ref",
                           part.args[i]->span, e.span);
          }
        }
      });
    }, [](const nir::Block&) {});
  }

public:
  LocalLoans(const nir::Function& function, const BorrowTargets& functions, const StorageAliases& aliases,
             std::vector<frontend::Diagnostic>& diagnostics)
      : function_(function), functions_(functions), aliases_(aliases), diagnostics_(diagnostics) {}

  void check(const auto& retained) {
    const auto cfg = nir::build_cfg(function_);
    std::vector<Point> points(cfg.nodes.size());
    for (const auto& node : cfg.nodes) {
      for (auto next : node.succ) points[next].predecessors.push_back(node.id);
      if (!node.stmt) continue;
      const auto& stmt = *node.stmt;
      if (const auto* let = std::get_if<Stmt::Let>(&stmt.node);
          let && (let->is_ref || let->ty.borrowed_record)) declare(node, *let);
      if (const auto* ret = std::get_if<Stmt::Return>(&stmt.node);
          ret && ret->value && function_.borrows.returns_loan()) check_return(*ret->value);
      auto& point = points[node.id];
      collect(node, point, retained);
      // A later argument can suspend after an earlier reference was
      // selected, before the completed binding has its first use.
      if (const auto* let = std::get_if<Stmt::Let>(&stmt.node);
          let && loans_.contains(let->var) && point.suspension) {
        lifetime_error(diagnostics_, "NBL-T168", "borrow initializer may suspend: " + let->name,
                       *point.suspension, stmt.span);
      }
    }

    // Walk backwards from actual uses, stopping at the defining statement.
    // This keeps loop back-edges live without extending a borrow into a
    // sibling branch that cannot reach another use.
    std::vector<VarId> visited(points.size());
    for (const auto& node : cfg.nodes) {
      if (!node.stmt) continue;
      const auto* let = std::get_if<Stmt::Let>(&node.stmt->node);
      if (!let || !loans_.contains(let->var)) continue;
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
