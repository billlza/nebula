#include "passes/call_target_resolver.hpp"

#include "nir/visit.hpp"
#include "passes/forward_dataflow.hpp"

#include <type_traits>
#include <unordered_set>
#include <utility>

namespace nebula::passes {

namespace {

using nebula::frontend::Ty;
using nebula::nir::CallKind;
using nebula::nir::Expr;
using nebula::nir::Function;
using nebula::nir::Stmt;
using nebula::nir::VarId;

// Missing entries are unknown. Only a proven callable identity needs storage.
using Env = std::unordered_map<VarId, std::string>;

static ResolvedTargetState join_state(const ResolvedTargetState& lhs,
                                      const ResolvedTargetState& rhs) {
  if (!lhs.is_known() || !rhs.is_known()) return ResolvedTargetState::unknown();
  if (lhs.callee != rhs.callee) return ResolvedTargetState::unknown();
  return ResolvedTargetState::known(lhs.callee);
}

static ResolvedTargetState env_get(const Env& env, VarId var) {
  if (var == 0) return ResolvedTargetState::unknown();
  auto it = env.find(var);
  if (it == env.end()) return ResolvedTargetState::unknown();
  return ResolvedTargetState::known(it->second);
}

static void record_call_resolution(FunctionCallTargetResolution& out,
                                   const Expr::Call* call,
                                   const ResolvedTargetState& observed) {
  if (call == nullptr) return;
  auto it = out.by_call.find(call);
  if (it == out.by_call.end()) {
    out.by_call.insert({call, observed});
    return;
  }
  it->second = join_state(it->second, observed);
}

static bool join_env(Env& dst, const Env& src) {
  return std::erase_if(dst, [&](const auto& item) {
    auto it = src.find(item.first);
    return it == src.end() || it->second != item.second;
  }) != 0;
}

static ResolvedTargetState callable_state_from_expr(const Expr& e,
                                                    const Env& env,
                                                    const std::unordered_set<std::string>& known_functions) {
  return std::visit(
      [&](auto&& n) -> ResolvedTargetState {
        using N = std::decay_t<decltype(n)>;
        if constexpr (std::is_same_v<N, Expr::VarRef>) {
          if (n.var != 0) return env_get(env, n.var);
          const std::string target = nebula::nir::varref_target_identity(n);
          if (known_functions.find(target) != known_functions.end()) {
            return ResolvedTargetState::known(target);
          }
          return ResolvedTargetState::unknown();
        } else {
          return ResolvedTargetState::unknown();
        }
      },
      e.node);
}

static void transfer_stmt(const Stmt& stmt, Env& env,
                          const std::unordered_set<std::string>& known_functions,
                          FunctionCallTargetResolution& out) {
  // All expression reads happen before this statement changes a binding.
  nir::visit_statement_parts(stmt, [&](const Expr& root) {
    nir::walk_expr(root, [&](const Expr&, const auto& node) {
      if constexpr (std::is_same_v<std::decay_t<decltype(node)>, Expr::Call>) {
        if (node.kind == CallKind::Indirect) {
          record_call_resolution(out, &node, env_get(env, node.callee_var));
        }
      }
    });
  }, [](const nir::Block&) {});

  if (const auto* decl = std::get_if<Stmt::Declare>(&stmt.node)) {
    env.erase(decl->var);
  } else if (const auto* let = std::get_if<Stmt::Let>(&stmt.node)) {
    if (let->ty.kind == Ty::Kind::Callable) {
      auto target = callable_state_from_expr(*let->value, env, known_functions);
      if (target.is_known()) {
        env.insert_or_assign(let->var, std::move(target.callee));
        return;
      }
    }
    env.erase(let->var);
  } else if (const auto* assign = std::get_if<Stmt::AssignVar>(&stmt.node)) {
    if (assign->ty.kind == Ty::Kind::Callable) env.erase(assign->var);
  }
}

static FunctionCallTargetResolution resolve_function(
    const Function& fn, const std::unordered_set<std::string>& known_functions) {
  FunctionCallTargetResolution out;
  detail::solve_forward(nir::build_cfg(fn), Env{}, [&](const Stmt& stmt, Env& env) {
    transfer_stmt(stmt, env, known_functions, out);
  }, join_env);
  return out;
}

} // namespace

CallTargetResolution run_call_target_resolver(const nebula::nir::Program& p) {
  std::unordered_set<std::string> known_functions;
  known_functions.reserve(p.items.size() + 1);
  known_functions.insert("expect_eq");
  known_functions.insert("print");
  known_functions.insert("panic");
  known_functions.insert("assert");
  known_functions.insert("argc");
  known_functions.insert("argv");
  known_functions.insert("args_count");
  known_functions.insert("args_get");
  for (const auto& item : p.items) {
    if (!std::holds_alternative<nebula::nir::Function>(item.node)) continue;
    const auto& fn = std::get<nebula::nir::Function>(item.node);
    known_functions.insert(nebula::nir::function_identity(fn));
  }

  CallTargetResolution out;
  for (const auto& item : p.items) {
    if (!std::holds_alternative<nebula::nir::Function>(item.node)) continue;
    const auto& fn = std::get<nebula::nir::Function>(item.node);
    out.by_function.insert({nebula::nir::function_identity(fn), resolve_function(fn, known_functions)});
  }
  return out;
}

} // namespace nebula::passes
