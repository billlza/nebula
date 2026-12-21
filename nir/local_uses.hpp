#pragma once

#include "nir/runtime_ops.hpp"
#include "frontend/builtin_types.hpp"

#include <algorithm>
#include <cstddef>
#include <type_traits>
#include <unordered_map>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::nir {

enum class ReadKind { Value, ByReference, ParseText, Field, Callee };

// Only a bare argument of std::json::parse can use the stringify snapshot.
// It is still an ordinary read for move analysis.
template <typename Visit>
void visit_local_reads(const nir::Expr& expr, const Visit& visit, ReadKind kind = ReadKind::Value) {
  using nir::Expr;
  std::visit(
      [&](const auto& node) {
        using N = std::decay_t<decltype(node)>;
        if constexpr (std::is_same_v<N, Expr::VarRef>) {
          if (node.var != 0) visit(node.var, kind);
        } else if constexpr (std::is_same_v<N, Expr::FieldRef>) {
          visit(node.base_var, kind == ReadKind::ByReference ? kind : ReadKind::Field);
        } else if constexpr (std::is_same_v<N, Expr::TempFieldRef>) {
          visit_local_reads(*node.base, visit);
        } else if constexpr (std::is_same_v<N, Expr::EnumIsVariant> ||
                             std::is_same_v<N, Expr::EnumPayload>) {
          visit_local_reads(*node.subject, visit);
        } else if constexpr (std::is_same_v<N, Expr::Unary> || std::is_same_v<N, Expr::Prefix> ||
                             std::is_same_v<N, Expr::Await>) {
          visit_local_reads(*node.inner, visit);
        } else if constexpr (std::is_same_v<N, Expr::Binary>) {
          visit_local_reads(*node.lhs, visit);
          visit_local_reads(*node.rhs, visit);
        } else if constexpr (std::is_same_v<N, Expr::Call>) {
          if (node.kind == nir::CallKind::Indirect) visit(node.callee_var, ReadKind::Callee);
          const bool parse = node.args.size() == 1 && is_direct_std_call(node, "json", "parse");
          for (std::size_t i = 0; i < node.args.size(); ++i) {
            const bool by_ref = i < node.args_ref.size() && node.args_ref[i];
            const auto mode = by_ref ? ReadKind::ByReference
                                     : (parse ? ReadKind::ParseText : ReadKind::Value);
            visit_local_reads(*node.args[i], visit, mode);
          }
        } else if constexpr (std::is_same_v<N, Expr::Closure>) {
          for (std::size_t i = 0; i < node.captures.size(); ++i) {
            const bool loan = node.mode(i) != frontend::CaptureMode::Snapshot;
            visit_local_reads(*node.captures[i], visit, loan ? ReadKind::ByReference : ReadKind::Value);
          }
        } else if constexpr (std::is_same_v<N, Expr::Construct>) {
          for (std::size_t i = 0; i < node.args.size(); ++i) {
            const auto& layout = expr.ty.borrowed_record;
            const bool ref = layout && layout->by_ref.at(i);
            visit_local_reads(*node.args[i], visit, ref ? ReadKind::ByReference : ReadKind::Value);
          }
        } else if constexpr (std::is_same_v<N, Expr::Match>) {
          visit_local_reads(*node.subject, visit);
          for (const auto& arm : node.arms) {
            if (arm->guard) visit_local_reads(*arm->guard, visit);
            visit_local_reads(*arm->value, visit);
          }
        } else {
          static_assert(std::is_same_v<N, Expr::IntLit> || std::is_same_v<N, Expr::BoolLit> ||
                        std::is_same_v<N, Expr::FloatLit> || std::is_same_v<N, Expr::StringLit>);
        }
      },
      expr.node);
}

inline bool reads_var(const nir::Expr& expr, nir::VarId target) {
  bool found = false;
  visit_local_reads(expr, [&](nir::VarId id, ReadKind) { found |= id == target; });
  return found;
}

// Statements and blocks are stable during emission. Index each function once,
// including nested expressions, so a constructor cannot consume a value read
// in another argument, a later statement, or a repeated loop condition.
class LocalUses {
public:
  explicit LocalUses(const nir::Function& fn) {
    if (!fn.body) return;
    uses_.reserve(fn.body->stmts.size() + fn.params.size());
    collect(*fn.body);
    // An ordinary read may coincide with a later shared read through a
    // different name. Propagate last uses back along declaration edges,
    // including nested reborrows, before deciding whether to move.
    for (auto it = loans_.rbegin(); it != loans_.rend(); ++it) {
      const auto& [child, parent] = *it;
      const auto& use = uses_.at(child);
      auto& through = uses_.at(parent).last_indirect;
      through = std::max({through, use.last_direct, use.last_indirect});
    }

    // A synchronous input outlives all of its local bindings. Keep snapshots
    // across suspension, explicit mutable inputs and any write or ref use.
    if (fn.is_async || std::ranges::any_of(fn.params, &nir::Param::is_ref)) return;
    for (const auto& param : fn.params) {
      const auto it = uses_.find(param.var);
      if (it != uses_.end() && !it->second.assigned) it->second.stable_input = true;
    }
  }

  bool assigned(nir::VarId id) const {
    const auto it = uses_.find(id);
    return it != uses_.end() && it->second.assigned;
  }

  bool stable_input(nir::VarId id) const {
    const auto it = uses_.find(id);
    return it != uses_.end() && it->second.stable_input;
  }

  bool stable_operand(nir::VarId id) const {
    const auto it = uses_.find(id);
    return it != uses_.end() && !it->second.assigned &&
           (it->second.declared_in || it->second.stable_input);
  }

  bool called_only(nir::VarId id) const {
    const auto it = uses_.find(id);
    return it != uses_.end() && it->second.last_read && !it->second.assigned &&
           !it->second.non_call_read;
  }

  bool fields_only(nir::VarId id) const {
    const auto it = uses_.find(id);
    return it != uses_.end() && it->second.last_read && !it->second.assigned &&
           !it->second.whole_read;
  }

  bool parse_only(nir::VarId id) const {
    const auto it = uses_.find(id);
    return it != uses_.end() && it->second.last_read && !it->second.assigned &&
           !it->second.needs_value;
  }

  bool can_move(nir::VarId id, const nir::Block* block, const nir::Stmt* stmt) const {
    const auto it = uses_.find(id);
    if (it == uses_.end() || !block || !stmt) return false;
    const auto& use = it->second;
    return use.declared_in == block && use.last_read == stmt && !use.multiple_reads &&
           use.last_direct > use.last_indirect &&
           !std::holds_alternative<nir::Stmt::While>(stmt->node) &&
           !std::holds_alternative<nir::Stmt::For>(stmt->node);
  }

private:
  struct Use {
    const nir::Block* declared_in = nullptr;
    const nir::Stmt* last_read = nullptr;
    std::size_t last_direct = 0;
    std::size_t last_indirect = 0;
    bool multiple_reads = false;
    bool assigned = false;
    bool needs_value = false;
    bool whole_read = false;
    bool non_call_read = false;
    bool stable_input = false;
  };
  std::unordered_map<nir::VarId, Use> uses_;
  std::vector<std::pair<VarId, VarId>> loans_;
  std::size_t position_ = 0;

  void collect(const nir::Block& block) {
    using nir::Stmt;
    for (const auto& stmt : block.stmts) {
      ++position_;
      const auto read = [&](nir::VarId id, ReadKind kind) {
        auto& use = uses_[id];
        use.multiple_reads = use.last_read == &stmt;
        use.last_read = &stmt;
        use.last_direct = position_;
        use.assigned |= kind == ReadKind::ByReference;
        use.needs_value |= kind != ReadKind::ParseText;
        use.whole_read |= kind != ReadKind::Field;
        use.non_call_read |= kind != ReadKind::Callee;
      };
      std::visit(
          [&](const auto& node) {
            using S = std::decay_t<decltype(node)>;
            if constexpr (std::is_same_v<S, Stmt::Declare>) {
              uses_[node.var].declared_in = &block;
            } else if constexpr (std::is_same_v<S, Stmt::Let>) {
              // Moving a reference would consume its owner's storage.
              auto& binding = uses_[node.var];
              if (!node.is_ref) binding.declared_in = &block;
              // Delayed calls keep reference arguments and borrowed
              // environments alive until the future's last use.
              const auto* closure = std::get_if<Expr::Closure>(&node.value->node);
              const bool future = frontend::is_future_ty(node.ty);
              if (node.is_ref || node.ty.borrowed_record || future ||
                  (closure && closure->scoped()) || node.ty.kind == frontend::Ty::Kind::Callable) {
                visit_local_reads(*node.value, [&](VarId id, ReadKind kind) {
                  read(id, kind);
                  if (kind == ReadKind::ByReference || (future && kind == ReadKind::Callee))
                    loans_.emplace_back(node.var, id);
                }, node.is_ref ? ReadKind::ByReference : ReadKind::Value);
              } else {
                visit_local_reads(*node.value, read);
              }
            } else if constexpr (std::is_same_v<S, Stmt::Return>) {
              visit_local_reads(*node.value, read);
            } else if constexpr (std::is_same_v<S, Stmt::ExprStmt>) {
              visit_local_reads(*node.expr, read);
            } else if constexpr (std::is_same_v<S, Stmt::AssignVar>) {
              uses_[node.var].assigned = true;
              visit_local_reads(*node.value, read);
            } else if constexpr (std::is_same_v<S, Stmt::AssignField>) {
              read(node.base_var, ReadKind::ByReference);
              visit_local_reads(*node.value, read);
            } else if constexpr (std::is_same_v<S, Stmt::If>) {
              visit_local_reads(*node.cond, read);
              collect(node.then_body);
              if (node.else_body) collect(*node.else_body);
            } else if constexpr (std::is_same_v<S, Stmt::For>) {
              visit_local_reads(*node.start, read);
              visit_local_reads(*node.end, read);
              collect(node.body);
            } else if constexpr (std::is_same_v<S, Stmt::While>) {
              visit_local_reads(*node.cond, read);
              collect(node.body);
            } else if constexpr (std::is_same_v<S, Stmt::Region> || std::is_same_v<S, Stmt::Unsafe>) {
              collect(node.body);
            } else {
              static_assert(std::is_same_v<S, Stmt::Break> || std::is_same_v<S, Stmt::Continue>);
            }
          },
          stmt.node);
    }
  }
};

} // namespace nebula::nir
