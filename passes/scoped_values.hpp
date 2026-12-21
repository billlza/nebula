#pragma once

#include "passes/handle_flow.hpp"
#include "passes/closure_loans.hpp"
#include "frontend/builtin_types.hpp"

#include <algorithm>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace nebula::passes::detail {

// A borrowed environment may cross a return only through checked sources.
// A cold future borrowing a caller's storage must be consumed by that caller.
// Keep these facts on binding IDs, never on a name or an erased signature.
class ScopedValues {
  using Expr = nir::Expr;
  using Stmt = nir::Stmt;
  using VarId = nir::VarId;
  using NodeId = nir::NodeId;
  enum class Kind { Closure, AsyncClosure, Future };
  struct Entry {
    Kind kind;
    NodeId declaration;
    const nir::Function *origin = nullptr;
    bool awaited = false;
  };

  const BorrowTargets &functions_;
  const StorageAliases &aliases_;
  LoanSources &sources_;
  std::vector<frontend::Diagnostic> &diagnostics_;
  std::unordered_map<VarId, Entry> entries_;
  HandleFlow handles_;
  ClosureLoans closures_;

  void reject(const Entry &entry, const frontend::Span &use, const nir::Cfg &cfg) const {
    const bool future = entry.kind == Kind::Future;
    lifetime_error(diagnostics_, future ? "NBL-T187" : "NBL-T186",
                   future
                     ? "a borrowed future can only be awaited in its original scope"
                     : "borrowing closure requires a local call or a verified synchronous callback",
                   use, cfg.nodes.at(entry.declaration).stmt->span);
  }

public:
  ScopedValues(const BorrowTargets &targets, const StorageAliases &aliases, LoanSources &sources,
               std::vector<frontend::Diagnostic> &diagnostics)
      : functions_(targets), aliases_(aliases), sources_(sources), diagnostics_(diagnostics),
        closures_(targets, aliases, sources) {}

  bool contains(VarId id) const { return entries_.contains(id); }

  void check_return(const nir::Function &fn, const Expr &value) {
    if (fn.borrows.closure_result)
      closures_.check(fn, value, diagnostics_);
    else
      sources_.check_return(value);
  }

  bool is_async_call(const Expr::Call &call) const {
    if (call.kind == nir::CallKind::Indirect) {
      const auto it = entries_.find(call.callee_var);
      return it != entries_.end() && it->second.kind == Kind::AsyncClosure;
    }
    const auto *target = functions_.resolve(call);
    return target && target->borrows.scoped_async;
  }

  void declare(const nir::CfgNode &node, const Stmt::Let &binding) {
    if (binding.is_ref)
      return;
    const auto &rhs = binding.value->node;
    if (const auto *literal = std::get_if<Expr::Closure>(&rhs); literal && literal->scoped()) {
      const auto *target = functions_.lookup(literal->target.display_name());
      if (!target) {
        lifetime_error(diagnostics_, "NBL-T186", "unresolved borrowing closure",
                       binding.value->span, node.stmt->span);
        return;
      }
      const auto kind = target->is_async ? Kind::AsyncClosure : Kind::Closure;
      entries_.emplace(binding.var, Entry{kind, node.id, target});
      for (std::size_t i = 0; i < literal->captures.size(); ++i) {
        const auto mode = literal->mode(i);
        if (!is_capture_loan(mode))
          continue;
        const auto &operand = *literal->captures[i];
        if (auto place = aliases_.place(operand)) {
          sources_.borrow(binding.var, std::move(*place), mode == frontend::CaptureMode::Shared);
        } else {
          lifetime_error(diagnostics_, "NBL-T186", "capture requires a rooted place", operand.span,
                         node.stmt->span);
        }
      }
      return;
    }

    const auto *call = std::get_if<Expr::Call>(&rhs);
    if (!call) return;
    const auto *target = functions_.resolve(*call);
    if (target && target->borrows.closure_result) {
      if (closures_.bind(binding))
        entries_.emplace(binding.var, Entry{Kind::Closure, node.id});
      else
        lifetime_error(diagnostics_, "NBL-T251", "factory requires rooted capture inputs",
                       binding.value->span, node.stmt->span);
      return;
    }
    if (!is_async_call(*call)) return;
    const auto *origin = call->kind == nir::CallKind::Indirect
                             ? entries_.at(call->callee_var).origin : target;
    entries_.emplace(binding.var, Entry{Kind::Future, node.id, origin});
    if (call->kind == nir::CallKind::Indirect) {
      // Borrow the closure exclusively if any capture is mutable. Carry
      // permissions separately so other shared sources remain readable.
      sources_.borrow_environment(binding.var, call->callee_var, call->callee);
      return;
    }
    const auto &contract = functions_.resolve(*call)->borrows;
    for (std::size_t i : contract.bounded) {
      const auto &operand = *call->args.at(i);
      if (auto place = aliases_.place(operand)) {
        sources_.borrow(binding.var, std::move(*place), contract.reads(i));
      } else {
        lifetime_error(diagnostics_, "NBL-T187", "async loan requires a rooted place", operand.span,
                       node.stmt->span);
      }
    }
  }

  void check_worker(const nir::Cfg &cfg, const Expr &arg, frontend::Span join) {
    const auto id = std::get<Expr::VarRef>(arg.node).var;
    const auto it = entries_.find(id);
    if (it == entries_.end() || it->second.kind != Kind::Future || !it->second.origin) {
      lifetime_error(diagnostics_, "NBL-T262", "threaded join needs a named scoped future",
                     arg.span, join);
      return;
    }
    const auto &decl = *cfg.nodes.at(it->second.declaration).stmt;
    const auto &call = std::get<Expr::Call>(std::get<Stmt::Let>(decl.node).value->node);
    if (auto issue = functions_.thread_issue(*it->second.origin, call))
      lifetime_error(diagnostics_, "NBL-T263", std::move(issue->message), arg.span, issue->origin);
  }

  void access(const nir::Cfg &cfg, const nir::CfgNode &node, VarId id, frontend::Span span,
              bool awaited, bool call_only = false, const BorrowPlace *handle = nullptr,
              bool by_ref = false) {
    auto it = entries_.find(id);
    if (it == entries_.end()) {
      if (handle && id) {
        if (!by_ref && sources_.borrowed(id)) {
          lifetime_error(diagnostics_, "NBL-T189",
                         "cannot consume a handle through borrowed storage", span, node.stmt->span);
        } else
          handles_.use(*handle, node.id, by_ref);
      }
      return;
    }
    auto &entry = it->second;
    if (call_only && entry.kind == Kind::Closure)
      return;
    if (awaited && handle && entry.kind == Kind::Future) {
      entry.awaited = true;
      handles_.use(*handle, node.id, false);
    } else
      reject(entry, span, cfg);
  }

  void check_consumption(const nir::Cfg &cfg) {
    for (const auto &[id, entry] : entries_) {
      if (entry.kind != Kind::Future || entry.awaited)
        continue;
      const auto span = cfg.nodes.at(entry.declaration).stmt->span;
      lifetime_error(diagnostics_, "NBL-T187", "borrowed future is never awaited", span, span);
    }
    handles_.check(cfg, aliases_, [&](VarId id) { return contains(id); }, diagnostics_);
  }
};

} // namespace nebula::passes::detail
