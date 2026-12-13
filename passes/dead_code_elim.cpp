#include "passes/dead_code_elim.hpp"

#include "nir/visit.hpp"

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

void count_block(const Block& b, Counts& cnt);

void count_stmt(const Stmt& stmt, Counts& cnt) {
  std::visit([&](const auto& node) {
    using S = std::decay_t<decltype(node)>;
    if constexpr (std::is_same_v<S, Stmt::Declare> || std::is_same_v<S, Stmt::For> ||
                  std::is_same_v<S, Stmt::AssignVar>) {
      ++cnt[node.var].occurrences;
    } else if constexpr (std::is_same_v<S, Stmt::Let>) {
      auto& binding = cnt[node.var];
      ++binding.occurrences;
      binding.initializer = node.value.get();
    } else if constexpr (std::is_same_v<S, Stmt::AssignField>) {
      ++cnt[node.base_var].occurrences;
    }
  }, stmt.node);
  visit_statement_parts(stmt, [&](const Expr& expr) {
    visit_expr_vars(expr, [&](VarId var) { ++cnt[var].occurrences; });
  }, [&](const Block& nested) { count_block(nested, cnt); });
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
    visit_expr_vars(*binding.initializer, [&](VarId var) {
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
