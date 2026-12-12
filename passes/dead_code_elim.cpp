#include "passes/dead_code_elim.hpp"

#include <type_traits>
#include <unordered_map>
#include <variant>
#include <vector>

namespace nebula::passes {
namespace {

using namespace nebula::nir;

// ---------------------------------------------------------------------------
// Purity: an expression is pure when evaluating it has no observable effect, so
// a binding that captures it and is never read can be dropped. We are
// deliberately conservative — anything that could call user code, suspend, or
// branch on side-effecting arms (Call / Await / Match) is treated as impure.
// ---------------------------------------------------------------------------
bool is_pure(const Expr& e);

bool all_pure(const std::vector<ExprPtr>& xs) {
  for (const auto& x : xs) {
    if (x && !is_pure(*x)) return false;
  }
  return true;
}

bool is_pure(const Expr& e) {
  return std::visit(
      [](const auto& n) -> bool {
        using T = std::decay_t<decltype(n)>;
        (void)n;
        if constexpr (std::is_same_v<T, Expr::IntLit> || std::is_same_v<T, Expr::BoolLit> ||
                      std::is_same_v<T, Expr::FloatLit> || std::is_same_v<T, Expr::StringLit> ||
                      std::is_same_v<T, Expr::VarRef> || std::is_same_v<T, Expr::FieldRef>) {
          return true;
        } else if constexpr (std::is_same_v<T, Expr::TempFieldRef>) {
          return n.base && is_pure(*n.base);
        } else if constexpr (std::is_same_v<T, Expr::Construct>) {
          return all_pure(n.args);
        } else if constexpr (std::is_same_v<T, Expr::Binary>) {
          return n.lhs && n.rhs && is_pure(*n.lhs) && is_pure(*n.rhs);
        } else if constexpr (std::is_same_v<T, Expr::Unary>) {
          return n.inner && is_pure(*n.inner);
        } else if constexpr (std::is_same_v<T, Expr::Prefix>) {
          return n.inner && is_pure(*n.inner);
        } else if constexpr (std::is_same_v<T, Expr::EnumIsVariant>) {
          return n.subject && is_pure(*n.subject);
        } else if constexpr (std::is_same_v<T, Expr::EnumPayload>) {
          return n.subject && is_pure(*n.subject);
        } else {
          // Call, Await, Match: conservatively impure.
          return false;
        }
      },
      e.node);
}

// ---------------------------------------------------------------------------
// Occurrence counting: every place a VarId textually appears, whether a
// definition or a use. A `let` whose variable appears exactly once (only at its
// own definition) is referenced nowhere else and is a removal candidate. VarIds
// are unique per binding, so count == 1 is a sound liveness under-approximation.
// ---------------------------------------------------------------------------
struct Binding {
  std::size_t occurrences{};
  const Expr* initializer = nullptr;
  bool removed = false;
};

using Counts = std::unordered_map<VarId, Binding>;

template <typename Visit>
void visit_vars(const Expr& e, const Visit& visit) {
  std::visit(
      [&](const auto& n) {
        using T = std::decay_t<decltype(n)>;
        (void)n;
        if constexpr (std::is_same_v<T, Expr::VarRef>) {
          visit(n.var);
        } else if constexpr (std::is_same_v<T, Expr::FieldRef>) {
          visit(n.base_var);
        } else if constexpr (std::is_same_v<T, Expr::Call>) {
          if (n.kind == CallKind::Indirect) visit(n.callee_var);
          for (const auto& a : n.args) {
            if (a) visit_vars(*a, visit);
          }
        } else if constexpr (std::is_same_v<T, Expr::TempFieldRef>) {
          if (n.base) visit_vars(*n.base, visit);
        } else if constexpr (std::is_same_v<T, Expr::EnumIsVariant> ||
                             std::is_same_v<T, Expr::EnumPayload>) {
          if (n.subject) visit_vars(*n.subject, visit);
        } else if constexpr (std::is_same_v<T, Expr::Construct>) {
          for (const auto& a : n.args) {
            if (a) visit_vars(*a, visit);
          }
        } else if constexpr (std::is_same_v<T, Expr::Binary>) {
          if (n.lhs) visit_vars(*n.lhs, visit);
          if (n.rhs) visit_vars(*n.rhs, visit);
        } else if constexpr (std::is_same_v<T, Expr::Unary> ||
                             std::is_same_v<T, Expr::Prefix> || std::is_same_v<T, Expr::Await>) {
          if (n.inner) visit_vars(*n.inner, visit);
        } else if constexpr (std::is_same_v<T, Expr::Match>) {
          if (n.subject) visit_vars(*n.subject, visit);
          for (const auto& arm : n.arms) {
            if (!arm) continue;
            if (arm->payload_binding) visit(arm->payload_binding->var);
            for (const auto& sb : arm->payload_struct_bindings) visit(sb.binding.var);
            if (arm->value) visit_vars(*arm->value, visit);
          }
        } else {
          // Literals carry no VarId.
        }
      },
      e.node);
}

void count_expr(const Expr& e, Counts& cnt) {
  visit_vars(e, [&](VarId var) { ++cnt[var].occurrences; });
}

void count_block(const Block& b, Counts& cnt);

void count_stmt(const Stmt& s, Counts& cnt) {
  std::visit(
      [&](const auto& n) {
        using T = std::decay_t<decltype(n)>;
        (void)n;
        if constexpr (std::is_same_v<T, Stmt::Declare>) {
          ++cnt[n.var].occurrences;
        } else if constexpr (std::is_same_v<T, Stmt::Let>) {
          auto& binding = cnt[n.var];
          ++binding.occurrences;
          binding.initializer = n.value.get();
          if (n.value) count_expr(*n.value, cnt);
        } else if constexpr (std::is_same_v<T, Stmt::Return>) {
          if (n.value) count_expr(*n.value, cnt);
        } else if constexpr (std::is_same_v<T, Stmt::ExprStmt>) {
          if (n.expr) count_expr(*n.expr, cnt);
        } else if constexpr (std::is_same_v<T, Stmt::AssignVar>) {
          ++cnt[n.var].occurrences;
          if (n.value) count_expr(*n.value, cnt);
        } else if constexpr (std::is_same_v<T, Stmt::AssignField>) {
          ++cnt[n.base_var].occurrences;
          if (n.value) count_expr(*n.value, cnt);
        } else if constexpr (std::is_same_v<T, Stmt::Region> ||
                             std::is_same_v<T, Stmt::Unsafe>) {
          count_block(n.body, cnt);
        } else if constexpr (std::is_same_v<T, Stmt::If>) {
          if (n.cond) count_expr(*n.cond, cnt);
          count_block(n.then_body, cnt);
          if (n.else_body) count_block(*n.else_body, cnt);
        } else if constexpr (std::is_same_v<T, Stmt::For>) {
          ++cnt[n.var].occurrences;
          if (n.start) count_expr(*n.start, cnt);
          if (n.end) count_expr(*n.end, cnt);
          count_block(n.body, cnt);
        } else if constexpr (std::is_same_v<T, Stmt::While>) {
          if (n.cond) count_expr(*n.cond, cnt);
          count_block(n.body, cnt);
        } else {
          // Break, Continue: no VarIds.
        }
      },
      s.node);
}

void count_block(const Block& b, Counts& cnt) {
  for (const auto& s : b.stmts) count_stmt(s, cnt);
}

// Whenever a dead initializer is removed, only its operands can become
// newly dead. Visit each such operand once, including repeated uses of the
// same variable. Keep the IR intact until all initializer visits are over.
std::size_t mark_dead(Counts& counts) {
  std::vector<Binding*> pending;
  for (auto& [_, binding] : counts) {
    if (binding.initializer && binding.occurrences == 1) pending.push_back(&binding);
  }
  std::size_t removed = 0;
  while (!pending.empty()) {
    Binding& binding = *pending.back();
    pending.pop_back();
    if (!is_pure(*binding.initializer)) continue;
    binding.removed = true;
    ++removed;
    visit_vars(*binding.initializer, [&](VarId var) {
      auto& operand = counts.at(var);
      if (--operand.occurrences == 1 && operand.initializer) pending.push_back(&operand);
    });
  }
  return removed;
}

void erase_dead(Block& block, const Counts& counts) {
  for (auto& stmt : block.stmts) {
    std::visit(
        [&](auto& n) {
          using T = std::decay_t<decltype(n)>;
          if constexpr (std::is_same_v<T, Stmt::Region> || std::is_same_v<T, Stmt::Unsafe> ||
                        std::is_same_v<T, Stmt::For> || std::is_same_v<T, Stmt::While>) {
            erase_dead(n.body, counts);
          } else if constexpr (std::is_same_v<T, Stmt::If>) {
            erase_dead(n.then_body, counts);
            if (n.else_body) erase_dead(*n.else_body, counts);
          }
        },
        stmt.node);
  }
  std::erase_if(block.stmts, [&](const Stmt& stmt) {
    const auto* let = std::get_if<Stmt::Let>(&stmt.node);
    return let && counts.at(let->var).removed;
  });
}

} // namespace

DeadCodeElimResult run_dead_code_elim(Program& p) {
  DeadCodeElimResult res;
  for (auto& item : p.items) {
    if (!std::holds_alternative<Function>(item.node)) continue;
    auto& fn = std::get<Function>(item.node);
    if (!fn.body) continue;
    Counts counts;
    count_block(*fn.body, counts);
    const auto removed = mark_dead(counts);
    if (removed != 0) erase_dead(*fn.body, counts);
    res.removed_bindings += removed;
  }
  return res;
}

} // namespace nebula::passes
