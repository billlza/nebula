#pragma once

#include "nir/visit.hpp"

#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace nebula::passes::detail {

// A caller may lend its environment to a synchronous callback parameter
// only if the body uses it as an indirect callee or forwards it to another
// proved parameter. Copying it into a local, aggregate or capture is a read
// of the value and fails this proof. Cycles without a proof stay unknown.
class CallbackUses {
  using Param = nir::Param;
  using Expr = nir::Expr;
  std::unordered_set<const Param *> proven_;

  static bool candidate(const nir::Function &fn, const Param &param) {
    return fn.body && !fn.is_async && !fn.is_extern && fn.annotations.empty() && !param.is_ref &&
           param.ty.kind == frontend::Ty::Kind::Callable;
  }

public:
  void analyze(const nir::Program &program, const auto &resolve) {
    struct Usage {
      std::size_t pending = 0;
      bool escapes = false;
      std::vector<const Param *> callers;
    };
    std::unordered_map<const Param *, Usage> graph;
    for (const auto &item : program.items) {
      const auto *fn = std::get_if<nir::Function>(&item.node);
      if (!fn)
        continue;
      std::unordered_map<nir::VarId, const Param *> parameters;
      for (const auto &param : fn->params) {
        if (!candidate(*fn, param))
          continue;
        parameters.emplace(param.var, &param);
        graph.try_emplace(&param);
      }
      if (parameters.empty())
        continue;
      std::unordered_set<const Expr *> forwarded;
      nir::walk_block_exprs(*fn->body, [&](const Expr &value, const auto &node) {
        using N = std::decay_t<decltype(node)>;
        if constexpr (std::is_same_v<N, Expr::Call>) {
          for (std::size_t i = 0; i < node.args.size(); ++i) {
            const auto *arg = node.args[i].get();
            const auto *ref = std::get_if<Expr::VarRef>(&arg->node);
            if (!ref)
              continue;
            const auto it = parameters.find(ref->var);
            if (it == parameters.end())
              continue;
            const auto *target = resolve(node);
            if (!target || i >= target->params.size() || !candidate(*target, target->params[i]))
              continue;
            graph[&target->params[i]].callers.push_back(it->second);
            ++graph.at(it->second).pending;
            forwarded.insert(arg);
          }
        } else if constexpr (std::is_same_v<N, Expr::VarRef>) {
          const auto it = parameters.find(node.var);
          if (it != parameters.end() && !forwarded.contains(&value))
            graph.at(it->second).escapes = true;
        }
      });
    }
    std::vector<const Param *> ready;
    for (const auto &[param, use] : graph)
      if (!use.pending && !use.escapes)
        ready.push_back(param);
    while (!ready.empty()) {
      const auto *param = ready.back();
      ready.pop_back();
      proven_.insert(param);
      for (auto *caller : graph.at(param).callers) {
        auto &use = graph.at(caller);
        --use.pending;
        if (!use.pending && !use.escapes)
          ready.push_back(caller);
      }
    }
  }

  bool contains(const Param &param) const { return proven_.contains(&param); }
};

} // namespace nebula::passes::detail
