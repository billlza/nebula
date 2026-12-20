#include "passes/escape_analysis.hpp"

#include "frontend/external_contract.hpp"
#include "nir/visit.hpp"
#include "passes/forward_dataflow.hpp"
#include "passes/param_dependencies.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <optional>
#include <queue>
#include <type_traits>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace nebula::passes {

namespace {

using nebula::nir::Expr;
using nebula::nir::Function;
using nebula::nir::Stmt;
using nebula::nir::VarId;

enum class EscapeState : std::uint8_t { KnownNoEscape = 0, KnownMayEscape = 1, Unknown = 2 };

static EscapeState join_escape(EscapeState lhs, EscapeState rhs) {
  return static_cast<EscapeState>(
      std::max(static_cast<std::uint8_t>(lhs), static_cast<std::uint8_t>(rhs)));
}

using DepSet = detail::ParamDependencies;

struct InternalFuncSummary {
  std::vector<char> return_depends_on_param;
  std::vector<EscapeState> param_escape;
};

using Env = std::unordered_map<VarId, DepSet>;

struct FunctionContext {
  const Function* fn = nullptr;
  const FunctionCallTargetResolution* resolution = nullptr;
};

struct CallGraph {
  std::vector<std::string> names;
  std::vector<FunctionContext> funcs;
  std::unordered_map<std::string, std::size_t> index_by_name;
  std::vector<std::vector<std::size_t>> edges;
  std::vector<bool> self_edge;
};

struct SccResult {
  std::vector<std::vector<std::size_t>> components;
  std::vector<std::size_t> component_of;
  std::vector<std::vector<std::size_t>> dag_edges;
  std::vector<std::size_t> topo_order;
};

static bool join_env(Env& dst, const Env& src) {
  bool changed = false;
  for (const auto& [var, dep] : src) {
    auto it = dst.find(var);
    if (it == dst.end()) {
      dst.insert({var, dep});
      changed = true;
    } else {
      changed = it->second.join(dep) || changed;
    }
  }
  return changed;
}

static DepSet dep_none(std::size_t n) { return DepSet(n); }

static DepSet dep_from_param(std::size_t nparams, std::size_t param_index) {
  DepSet d(nparams);
  d.set(param_index);
  return d;
}

static void mark_state_from_dep(const DepSet& d,
                                std::vector<EscapeState>& escaped_params,
                                EscapeState state) {
  d.for_each([&](std::size_t i) {
    escaped_params[i] = join_escape(escaped_params[i], state);
  });
}

static EscapeState summary_param_state(const InternalFuncSummary& s, std::size_t index) {
  if (index >= s.param_escape.size()) return EscapeState::Unknown;
  return s.param_escape[index];
}

static std::optional<std::string> resolve_call_target(const Expr::Call& call,
                                                      const FunctionCallTargetResolution& resolution) {
  if (call.kind == nebula::nir::CallKind::Direct) return nebula::nir::call_target_identity(call);
  const auto resolved = resolution.resolve(&call);
  if (!resolved.is_known()) return std::nullopt;
  return resolved.callee;
}

// Payload bindings are arm-local. Read through the subject without mutating
// the CFG environment or allowing dependencies to leak into sibling arms.
struct ArmScope {
  const Expr::Match::Arm& arm;
  const DepSet& subject;
  const ArmScope* outer;

  bool binds(VarId var) const {
    if (arm.payload_binding && arm.payload_binding->var == var) return true;
    for (const auto& field : arm.payload_struct_bindings) {
      if (field.binding.var == var) return true;
    }
    return false;
  }
};

static DepSet eval_expr(const Expr& e,
                        const Env& env,
                        const std::unordered_map<std::string, InternalFuncSummary>& summaries,
                        const FunctionCallTargetResolution& call_resolution,
                        std::vector<EscapeState>& escaped_params,
                        std::size_t nparams,
                        const ArmScope* scope = nullptr) {
  const auto evaluate = [&](const Expr& child) {
    return eval_expr(child, env, summaries, call_resolution, escaped_params, nparams, scope);
  };
  const auto lookup = [&](VarId var) {
    if (var == 0) return dep_none(nparams);
    for (auto* enclosing = scope; enclosing; enclosing = enclosing->outer) {
      if (enclosing->binds(var)) return enclosing->subject;
    }
    auto it = env.find(var);
    if (it == env.end()) return dep_none(nparams);
    return it->second;
  };
  return std::visit(
      [&](auto&& n) -> DepSet {
        using N = std::decay_t<decltype(n)>;
        if constexpr (std::is_same_v<N, Expr::IntLit> || std::is_same_v<N, Expr::BoolLit> ||
                      std::is_same_v<N, Expr::FloatLit> || std::is_same_v<N, Expr::StringLit>) {
          return dep_none(nparams);
        } else if constexpr (std::is_same_v<N, Expr::VarRef>) {
          return lookup(n.var);
        } else if constexpr (std::is_same_v<N, Expr::FieldRef>) {
          return lookup(n.base_var);
        } else if constexpr (std::is_same_v<N, Expr::TempFieldRef>) {
          return evaluate(*n.base);
        } else if constexpr (std::is_same_v<N, Expr::EnumIsVariant> ||
                             std::is_same_v<N, Expr::EnumPayload>) {
          return evaluate(*n.subject);
        } else if constexpr (std::is_same_v<N, Expr::Construct> ||
                             std::is_same_v<N, Expr::Closure>) {
          DepSet out = dep_none(nparams);
          nir::for_each_expr_child(n, [&](const Expr& child) { out.join(evaluate(child)); });
          return out;
        } else if constexpr (std::is_same_v<N, Expr::Binary>) {
          DepSet out = evaluate(*n.lhs);
          out.join(evaluate(*n.rhs));
          return out;
        } else if constexpr (std::is_same_v<N, Expr::Unary> || std::is_same_v<N, Expr::Prefix> ||
                             std::is_same_v<N, Expr::Await>) {
          return evaluate(*n.inner);
        } else if constexpr (std::is_same_v<N, Expr::Match>) {
          const auto subject = evaluate(*n.subject);
          // Inspecting a discriminant alone does not return the subject.
          // Calls while evaluating it have already updated escaped_params.
          DepSet out = dep_none(nparams);
          for (const auto& arm : n.arms) {
            const ArmScope nested{*arm, subject, scope};
            out.join(eval_expr(*arm->value, env, summaries, call_resolution,
                               escaped_params, nparams, &nested));
          }
          return out;
        } else if constexpr (std::is_same_v<N, Expr::Call>) {
          std::vector<DepSet> arg_deps;
          arg_deps.reserve(n.args.size());
          for (const auto& arg : n.args) arg_deps.push_back(evaluate(*arg));

          const auto target = resolve_call_target(n, call_resolution);
          const auto sit = target.has_value() ? summaries.find(*target) : summaries.end();
          const bool summary_known = sit != summaries.end();

          // A lifted closure's trailing parameters refer to its environment.
          // An indirect call only has the aggregate provenance of that value.
          if (n.callee_var != 0) {
            const auto arity = summary_known ? sit->second.param_escape.size() : arg_deps.size() + 1;
            if (arity > arg_deps.size()) arg_deps.resize(arity, lookup(n.callee_var));
          }
          if (!summary_known) {
            for (const auto& d : arg_deps) {
              mark_state_from_dep(d, escaped_params, EscapeState::Unknown);
            }
            DepSet ret = dep_none(nparams);
            for (const auto& d : arg_deps) ret.join(d);
            return ret;
          }

          const auto& callee = sit->second;
          for (std::size_t i = 0; i < arg_deps.size() && i < callee.param_escape.size(); ++i) {
            const EscapeState param_state = summary_param_state(callee, i);
            if (param_state == EscapeState::KnownNoEscape) continue;
            mark_state_from_dep(arg_deps[i], escaped_params, param_state);
          }

          DepSet ret = dep_none(nparams);
          for (std::size_t i = 0;
               i < arg_deps.size() && i < callee.return_depends_on_param.size();
               ++i) {
            if (callee.return_depends_on_param[i]) ret.join(arg_deps[i]);
          }
          return ret;
        }
      },
      e.node);
}

static InternalFuncSummary analyze_function(
    const Function& f,
    const std::unordered_map<std::string, InternalFuncSummary>& summaries,
    const FunctionCallTargetResolution& call_resolution) {
  const std::size_t nparams = f.params.size();
  InternalFuncSummary out;
  out.return_depends_on_param.assign(nparams, 0);
  out.param_escape.assign(nparams, EscapeState::KnownNoEscape);

  // This summary contains only per-parameter information. Call graph and
  // recursive-component construction are independent of this transfer pass.
  if (nparams == 0) return out;

  Env entry_env;
  entry_env.reserve(nparams);
  for (std::size_t i = 0; i < nparams; ++i) {
    entry_env.insert({f.params[i].var, dep_from_param(nparams, i)});
  }
  DepSet return_deps(nparams);
  auto& escaped_states = out.param_escape;
  // Wrappers must not hide an unsafe callee's ability to retain a ref.
  if (std::find(f.annotations.begin(), f.annotations.end(), "unsafe") != f.annotations.end()) {
    for (std::size_t i = 0; i < nparams; ++i) {
      if (f.params[i].is_ref) escaped_states[i] = EscapeState::Unknown;
    }
  }

  auto transfer = [&](const Stmt& s, Env& env) {
    std::visit(
        [&](auto&& st) {
          using S = std::decay_t<decltype(st)>;
          if constexpr (std::is_same_v<S, Stmt::Declare>) {
            env.erase(st.var);
          } else if constexpr (std::is_same_v<S, Stmt::Let> ||
                               std::is_same_v<S, Stmt::AssignVar>) {
            // Evaluate before overwriting the old binding, including x = f(x).
            auto dep = eval_expr(*st.value, env, summaries, call_resolution, escaped_states, nparams);
            if constexpr (std::is_same_v<S, Stmt::AssignVar>) {
              // Assigning through a ref replaces its contents, never its address.
              for (std::size_t i = 0; i < nparams; ++i) {
                if (f.params[i].is_ref && f.params[i].var == st.var) {
                  if (!frontend::is_copy_scalar(st.value->ty)) {
                    mark_state_from_dep(dep, escaped_states, EscapeState::Unknown);
                  }
                  dep.set(i);
                  break;
                }
              }
            }
            env.insert_or_assign(st.var, std::move(dep));
          } else if constexpr (std::is_same_v<S, Stmt::AssignField>) {
            DepSet d =
                eval_expr(*st.value, env, summaries, call_resolution, escaped_states, nparams);
            mark_state_from_dep(d, escaped_states, EscapeState::Unknown);
          } else if constexpr (std::is_same_v<S, Stmt::ExprStmt>) {
            (void)eval_expr(*st.expr, env, summaries, call_resolution, escaped_states, nparams);
          } else if constexpr (std::is_same_v<S, Stmt::Return>) {
            DepSet d =
                eval_expr(*st.value, env, summaries, call_resolution, escaped_states, nparams);
            // Scalar results copy out of their source. Keep provenance during
            // evaluation: a nested call can still retain the original storage,
            // and aggregate construction and field writes need the full flow.
            if (!frontend::is_copy_scalar(st.value->ty)) {
              return_deps.join(d);
              mark_state_from_dep(d, escaped_states, EscapeState::KnownMayEscape);
            }
          } else if constexpr (std::is_same_v<S, Stmt::If>) {
            (void)eval_expr(*st.cond, env, summaries, call_resolution, escaped_states, nparams);
          } else if constexpr (std::is_same_v<S, Stmt::For>) {
            (void)eval_expr(*st.start, env, summaries, call_resolution, escaped_states, nparams);
            (void)eval_expr(*st.end, env, summaries, call_resolution, escaped_states, nparams);
          } else if constexpr (std::is_same_v<S, Stmt::While>) {
            (void)eval_expr(*st.cond, env, summaries, call_resolution, escaped_states, nparams);
          } else if constexpr (std::is_same_v<S, Stmt::Break> ||
                               std::is_same_v<S, Stmt::Continue>) {
            // no-op
          } else if constexpr (std::is_same_v<S, Stmt::Region> ||
                               std::is_same_v<S, Stmt::Unsafe>) {
            // No explicit node in CFG for wrapper blocks.
          }
        },
        s.node);
  };
  detail::solve_forward(nir::build_cfg(f), std::move(entry_env), transfer, join_env);

  return_deps.for_each([&](std::size_t i) { out.return_depends_on_param[i] = 1; });
  return out;
}

static CallGraph build_call_graph(const nebula::nir::Program& p,
                                  const CallTargetResolution& resolution) {
  CallGraph graph;
  for (const auto& item : p.items) {
    if (!std::holds_alternative<Function>(item.node)) continue;
    const auto& fn = std::get<Function>(item.node);
    if (fn.is_extern) continue;
    const std::string identity = nebula::nir::function_identity(fn);
    graph.index_by_name.insert({identity, graph.names.size()});
    graph.names.push_back(identity);
    graph.funcs.push_back(FunctionContext{&fn, nullptr});
  }

  graph.edges.resize(graph.names.size());
  graph.self_edge.assign(graph.names.size(), false);

  for (std::size_t i = 0; i < graph.names.size(); ++i) {
    const auto fit = resolution.by_function.find(graph.names[i]);
    static const FunctionCallTargetResolution kEmptyResolution{};
    graph.funcs[i].resolution = (fit == resolution.by_function.end()) ? &kEmptyResolution : &fit->second;

    std::unordered_set<std::size_t> out_edges;
    bool self_edge = false;
    if (graph.funcs[i].fn->body.has_value()) {
      nir::walk_block_exprs(*graph.funcs[i].fn->body, [&](const Expr&, const auto& node) {
        if constexpr (std::is_same_v<std::decay_t<decltype(node)>, Expr::Call>) {
          const auto target = resolve_call_target(node, *graph.funcs[i].resolution);
          if (!target) return;
          const auto found = graph.index_by_name.find(*target);
          if (found == graph.index_by_name.end()) return;
          out_edges.insert(found->second);
          if (found->second == i) self_edge = true;
        }
      });
    }
    graph.edges[i].assign(out_edges.begin(), out_edges.end());
    graph.self_edge[i] = self_edge;
  }

  return graph;
}

static SccResult compute_scc(const CallGraph& graph) {
  const std::size_t n = graph.names.size();
  SccResult out;
  out.component_of.assign(n, 0);

  std::vector<int> index(n, -1);
  std::vector<int> low(n, 0);
  std::vector<char> on_stack(n, 0);
  std::vector<std::size_t> stack;
  int next_index = 0;

  std::function<void(std::size_t)> dfs = [&](std::size_t v) {
    index[v] = next_index;
    low[v] = next_index;
    ++next_index;
    stack.push_back(v);
    on_stack[v] = 1;

    for (std::size_t w : graph.edges[v]) {
      if (index[w] == -1) {
        dfs(w);
        low[v] = std::min(low[v], low[w]);
      } else if (on_stack[w]) {
        low[v] = std::min(low[v], index[w]);
      }
    }

    if (low[v] != index[v]) return;

    std::vector<std::size_t> comp;
    while (!stack.empty()) {
      const std::size_t w = stack.back();
      stack.pop_back();
      on_stack[w] = 0;
      out.component_of[w] = out.components.size();
      comp.push_back(w);
      if (w == v) break;
    }
    out.components.push_back(std::move(comp));
  };

  for (std::size_t v = 0; v < n; ++v) {
    if (index[v] == -1) dfs(v);
  }

  out.dag_edges.assign(out.components.size(), {});
  std::vector<std::unordered_set<std::size_t>> dedup(out.components.size());
  std::vector<int> indegree(out.components.size(), 0);

  for (std::size_t v = 0; v < n; ++v) {
    const std::size_t cv = out.component_of[v];
    for (std::size_t w : graph.edges[v]) {
      const std::size_t cw = out.component_of[w];
      if (cv == cw) continue;
      if (!dedup[cv].insert(cw).second) continue;
      out.dag_edges[cv].push_back(cw);
      indegree[cw] += 1;
    }
  }

  std::queue<std::size_t> q;
  for (std::size_t c = 0; c < indegree.size(); ++c) {
    if (indegree[c] == 0) q.push(c);
  }

  while (!q.empty()) {
    const std::size_t c = q.front();
    q.pop();
    out.topo_order.push_back(c);
    for (std::size_t nxt : out.dag_edges[c]) {
      indegree[nxt] -= 1;
      if (indegree[nxt] == 0) q.push(nxt);
    }
  }

  if (out.topo_order.size() != out.components.size()) {
    out.topo_order.clear();
    for (std::size_t c = 0; c < out.components.size(); ++c) out.topo_order.push_back(c);
  }

  return out;
}

static bool is_nontrivial_component(const CallGraph& graph,
                                    const std::vector<std::size_t>& component) {
  if (component.size() > 1) return true;
  if (component.empty()) return false;
  return graph.self_edge[component.front()];
}

static InternalFuncSummary make_empty_summary(std::size_t nparams) {
  InternalFuncSummary out;
  out.return_depends_on_param.assign(nparams, 0);
  out.param_escape.assign(nparams, EscapeState::KnownNoEscape);
  return out;
}

static InternalFuncSummary make_unknown_summary(std::size_t nparams) {
  InternalFuncSummary out;
  out.return_depends_on_param.assign(nparams, 1);
  out.param_escape.assign(nparams, EscapeState::Unknown);
  return out;
}

static InternalFuncSummary make_extern_summary(const Function& fn) {
  const std::size_t nparams = fn.params.size();
  const auto contract = nebula::frontend::parse_external_escape_contract(fn.annotations, nparams);
  if (!contract.has_annotations || !contract.errors.empty()) {
    return make_unknown_summary(nparams);
  }

  InternalFuncSummary out = make_unknown_summary(nparams);
  if (contract.has_return_contract) {
    out.return_depends_on_param.assign(nparams, 0);
    if (!contract.returns_fresh) {
      for (std::size_t i = 0; i < contract.return_depends_on_param.size(); ++i) {
        out.return_depends_on_param[i] = contract.return_depends_on_param[i] ? 1 : 0;
      }
    }
  }

  for (std::size_t i = 0; i < contract.param_states.size(); ++i) {
    switch (contract.param_states[i]) {
    case nebula::frontend::ExternalEscapeState::Unspecified:
      break;
    case nebula::frontend::ExternalEscapeState::NoEscape:
      out.param_escape[i] = EscapeState::KnownNoEscape;
      break;
    case nebula::frontend::ExternalEscapeState::MayEscape:
      out.param_escape[i] = EscapeState::KnownMayEscape;
      break;
    case nebula::frontend::ExternalEscapeState::Unknown:
      out.param_escape[i] = EscapeState::Unknown;
      break;
    }
  }
  return out;
}

static bool has_valid_extern_contract(const Function& fn) {
  if (!fn.is_extern) return false;
  const auto contract = nebula::frontend::parse_external_escape_contract(fn.annotations, fn.params.size());
  return contract.has_annotations && contract.errors.empty();
}

static bool merge_summary(InternalFuncSummary& dst, const InternalFuncSummary& src) {
  bool changed = false;
  const std::size_t nret = std::min(dst.return_depends_on_param.size(), src.return_depends_on_param.size());
  for (std::size_t i = 0; i < nret; ++i) {
    if (dst.return_depends_on_param[i] || !src.return_depends_on_param[i]) continue;
    dst.return_depends_on_param[i] = 1;
    changed = true;
  }

  const std::size_t nparam = std::min(dst.param_escape.size(), src.param_escape.size());
  for (std::size_t i = 0; i < nparam; ++i) {
    const EscapeState joined = join_escape(dst.param_escape[i], src.param_escape[i]);
    if (joined == dst.param_escape[i]) continue;
    dst.param_escape[i] = joined;
    changed = true;
  }
  return changed;
}

static FuncEscapeSummary export_summary(const InternalFuncSummary& in) {
  FuncEscapeSummary out;
  out.return_depends_on_param.assign(in.return_depends_on_param.size(), false);
  out.param_may_escape.assign(in.param_escape.size(), false);
  out.param_escape_unknown.assign(in.param_escape.size(), false);

  for (std::size_t i = 0; i < in.return_depends_on_param.size(); ++i) {
    out.return_depends_on_param[i] = in.return_depends_on_param[i] != 0;
  }

  for (std::size_t i = 0; i < in.param_escape.size(); ++i) {
    const EscapeState state = in.param_escape[i];
    const bool unknown = state == EscapeState::Unknown;
    const bool may_escape = state != EscapeState::KnownNoEscape;
    out.param_escape_unknown[i] = unknown;
    out.param_may_escape[i] = may_escape || unknown;
  }

  return out;
}

} // namespace

EscapeAnalysisResult run_escape_analysis(const nebula::nir::Program& p,
                                         const CallTargetResolution& resolution,
                                         const EscapeAnalysisOptions& options) {
  const CallGraph graph = build_call_graph(p, resolution);
  const SccResult scc = compute_scc(graph);

  std::unordered_map<std::string, InternalFuncSummary> internal;
  internal.reserve(graph.names.size() + 1);

  internal.insert({"expect_eq", make_empty_summary(2)});
  internal.insert({"print", make_empty_summary(1)});
  internal.insert({"panic", make_empty_summary(1)});
  internal.insert({"assert", make_empty_summary(1)});
  internal.insert({"argc", make_empty_summary(0)});
  internal.insert({"argv", make_empty_summary(1)});
  internal.insert({"args_count", make_empty_summary(0)});
  internal.insert({"args_get", make_empty_summary(1)});
  for (std::size_t i = 0; i < graph.names.size(); ++i) {
    internal.insert({graph.names[i], make_empty_summary(graph.funcs[i].fn->params.size())});
  }
  for (const auto& item : p.items) {
    if (!std::holds_alternative<Function>(item.node)) continue;
    const auto& fn = std::get<Function>(item.node);
    if (!has_valid_extern_contract(fn)) continue;
    internal.insert({nebula::nir::function_identity(fn), make_extern_summary(fn)});
  }

  std::vector<std::size_t> scc_order = scc.topo_order;
  std::reverse(scc_order.begin(), scc_order.end());

  for (std::size_t comp_id : scc_order) {
    const auto& comp = scc.components[comp_id];
    const bool nontrivial = is_nontrivial_component(graph, comp);

    if (options.profile == EscapeAnalysisProfile::Fast && nontrivial) {
      for (std::size_t fn_index : comp) {
        internal[graph.names[fn_index]] =
            make_unknown_summary(graph.funcs[fn_index].fn->params.size());
      }
      continue;
    }

    if (options.profile == EscapeAnalysisProfile::Deep && nontrivial) {
      bool stabilized = false;
      for (std::size_t iter = 0; iter < 64; ++iter) {
        bool changed = false;
        for (std::size_t fn_index : comp) {
          const auto& fn_ctx = graph.funcs[fn_index];
          const InternalFuncSummary analyzed =
              analyze_function(*fn_ctx.fn, internal, *fn_ctx.resolution);
          changed = merge_summary(internal[graph.names[fn_index]], analyzed) || changed;
        }
        if (!changed) {
          stabilized = true;
          break;
        }
      }

      if (!stabilized) {
        for (std::size_t fn_index : comp) {
          internal[graph.names[fn_index]] =
              make_unknown_summary(graph.funcs[fn_index].fn->params.size());
        }
      }
      continue;
    }

    for (std::size_t fn_index : comp) {
      const auto& fn_ctx = graph.funcs[fn_index];
      const InternalFuncSummary analyzed =
          analyze_function(*fn_ctx.fn, internal, *fn_ctx.resolution);
      (void)merge_summary(internal[graph.names[fn_index]], analyzed);
    }
  }

  EscapeAnalysisResult out;
  out.by_function.reserve(internal.size());
  for (auto& [name, summary] : internal) {
    out.by_function.insert({name, export_summary(summary)});
  }
  return out;
}

EscapeAnalysisResult run_escape_analysis(const nebula::nir::Program& p,
                                         const CallTargetResolution& resolution) {
  EscapeAnalysisOptions options;
  options.profile = EscapeAnalysisProfile::Fast;
  return run_escape_analysis(p, resolution, options);
}

EscapeAnalysisResult run_escape_analysis(const nebula::nir::Program& p) {
  const auto resolution = run_call_target_resolver(p);
  EscapeAnalysisOptions options;
  options.profile = EscapeAnalysisProfile::Fast;
  return run_escape_analysis(p, resolution, options);
}

} // namespace nebula::passes
