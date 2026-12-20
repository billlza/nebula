#pragma once

#include "frontend/borrow_path.hpp"
#include "passes/forward_dataflow.hpp"
#include "passes/rep_owner_infer.hpp"

#include <algorithm>
#include <optional>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace nebula::passes::detail {

// A handle may denote more than one allocation after a control-flow join.
// Ordinary value copies and unique owners never share these storage sites.
using StorageSites = std::unordered_set<const nir::Stmt*>;

struct BorrowPlace {
  nir::VarId base_var{};
  frontend::BorrowPath path;
  const StorageSites* sites = nullptr;
  bool exact = true;

  bool overlaps(const BorrowPlace& other) const {
    if (!base_var || !other.base_var || !path.overlaps(other.path)) return false;
    if (base_var == other.base_var) return true;
    if (!sites || !other.sites) return false;
    for (auto* site : *sites) if (other.sites->contains(site)) return true;
    return false;
  }
};

class StorageAliases {
  using Stmt = nir::Stmt;
  using Expr = nir::Expr;
  using State = std::unordered_map<nir::VarId, StorageSites>;

  std::unordered_map<const Expr*, StorageSites> reads_;
  std::unordered_map<const Stmt*, StorageSites> writes_;

  static bool joined(State& state, const State& incoming) {
    bool changed = false;
    for (const auto& [id, sites] : incoming) {
      auto& dest = state[id];
      auto count = dest.size();
      dest.insert(sites.begin(), sites.end());
      changed |= dest.size() != count;
    }
    return changed;
  }

  static bool shared(const StorageDecision& d) {
    return d.owner == OwnerKind::Shared || d.rep == RepKind::Region;
  }

  void transfer(const Stmt& stmt, State& state, const FuncRepOwner& storage) {
    nir::visit_statement_parts(stmt, [&](const Expr& root) {
      nir::walk_expr(root, [&](const Expr& value, const auto& n) {
        using N = std::decay_t<decltype(n)>;
        if constexpr (std::is_same_v<N, Expr::VarRef> || std::is_same_v<N, Expr::FieldRef>) {
          const auto var = [&] {
            if constexpr (std::is_same_v<N, Expr::VarRef>) return n.var;
            else return n.base_var;
          }();
          if (auto it = state.find(var); it != state.end()) reads_[&value] = it->second;
        }
      });
    }, [](const nir::Block&) {});

    std::visit([&](const auto& n) {
      using N = std::decay_t<decltype(n)>;
      if constexpr (std::is_same_v<N, Stmt::AssignField>) {
        if (auto it = state.find(n.base_var); it != state.end()) writes_[&stmt] = it->second;
      } else if constexpr (std::is_same_v<N, Stmt::AssignVar> || std::is_same_v<N, Stmt::Let>) {
        const auto* dest = storage.local(n.var);
        if (!dest || !shared(*dest)) return;
        if (auto it = state.find(n.var); it != state.end()) writes_[&stmt] = it->second;
        if (const auto* var = std::get_if<Expr::VarRef>(&n.value->node)) {
          const auto* from = storage.local(var->var);
          const auto it = state.find(var->var);
          if (from && it != state.end() && dest->rep == from->rep && dest->region == from->region) {
            state.insert_or_assign(n.var, it->second);
            return;
          }
        }
        state.insert_or_assign(n.var, StorageSites{&stmt});
      }
    }, stmt.node);
  }

public:
  StorageAliases(const nir::Function& fn, const FuncRepOwner* storage) {
    if (!fn.body || !storage) return;
    std::size_t handles = 0;
    for (const auto& [id, decision] : storage->vars) {
      if (shared(decision) && ++handles == 2) break;
    }
    if (handles < 2) return;
    solve_forward(nir::build_cfg(fn), State{}, [&](const Stmt& s, State& state) {
      transfer(s, state, *storage);
    }, joined);
  }

  std::optional<BorrowPlace> place(const Expr& expr) const {
    const auto it = reads_.find(&expr);
    const auto* sites = it == reads_.end() ? nullptr : &it->second;
    if (const auto* var = std::get_if<Expr::VarRef>(&expr.node); var && var->var)
      return BorrowPlace{var->var, {var->name, std::nullopt}, sites};
    if (const auto* field = std::get_if<Expr::FieldRef>(&expr.node); field && field->base_var)
      return BorrowPlace{field->base_var, {field->base_name, field->field}, sites};
    return std::nullopt;
  }

  BorrowPlace write(const Stmt& s, BorrowPlace place) const {
    if (auto it = writes_.find(&s); it != writes_.end()) place.sites = &it->second;
    return place;
  }

  // The front end checks identical bindings. Only the representation pass
  // knows that distinct source names can carry the same mutable handle.
  void check_statement(const Stmt& stmt, const auto& targets, const auto& conflict) const {
    if (reads_.empty()) return;
    std::vector<const Expr*> refs, accesses;
    nir::visit_statement_parts(stmt, [&](const Expr& root) {
      nir::walk_expr(root, [&](const Expr& expr, const auto& part) {
        using N = std::decay_t<decltype(part)>;
        if constexpr (std::is_same_v<N, Expr::Call>) {
          const auto* target = targets.resolve(part);
          for (std::size_t i = 0; i < part.args_ref.size(); ++i) {
            if (!part.args_ref[i] || (target && target->borrows.reads(i))) continue;
            if (reads_.contains(part.args[i].get())) refs.push_back(part.args[i].get());
          }
        } else if constexpr (std::is_same_v<N, Expr::Closure>) {
          for (std::size_t i = 0; i < part.modes.size(); ++i) {
            const auto* operand = part.captures.at(i).get();
            if (part.mode(i) == frontend::CaptureMode::Exclusive && reads_.contains(operand))
              refs.push_back(operand);
          }
        } else if constexpr (std::is_same_v<N, Expr::Construct>) {
          if (!expr.ty.borrowed_record) return;
          for (std::size_t i = 0; i < part.args.size(); ++i)
            if (expr.ty.borrowed_record->mutable_field(i) && reads_.contains(part.args[i].get()))
              refs.push_back(part.args[i].get());
        } else if constexpr (std::is_same_v<N, Expr::VarRef> || std::is_same_v<N, Expr::FieldRef>) {
          if (reads_.contains(&expr)) accesses.push_back(&expr);
        }
      });
    }, [](const nir::Block&) {});
    for (auto* ref : refs) {
      const auto first = place(*ref);
      for (auto* use : accesses) {
        const auto other = place(*use);
        if (first && other && first->base_var != other->base_var && first->overlaps(*other)) {
          conflict(ref->span, use->span);
          return;
        }
      }
    }
  }
};

} // namespace nebula::passes::detail
