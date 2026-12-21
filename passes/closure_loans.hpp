#pragma once

#include "passes/loan_sources.hpp"

#include <cstddef>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::passes::detail {

// Fn<'a, 'b> carries a set of possible sources. Each capture must be
// justified by one of them. At a call site every candidate remains live,
// even if a different branch was selected by the factory.
class ClosureLoans {
  using Expr = nir::Expr;
  using Mode = frontend::CaptureMode;

  const BorrowTargets &functions_;
  const StorageAliases &aliases_;
  LoanSources &sources_;

  bool visit(const Expr &value, const auto &use) const {
    if (const auto *literal = std::get_if<Expr::Closure>(&value.node)) {
      const auto *body = functions_.lookup(literal->target.display_name());
      if (!body || body->is_async || !literal->scoped()) return false;
      for (std::size_t i = 0; i < literal->captures.size(); ++i) {
        if (literal->mode(i) == Mode::Snapshot) continue;
        auto source = aliases_.place(*literal->captures[i]);
        if (!source) return false;
        use(std::move(*source), literal->mode(i) == Mode::Shared);
      }
      return true;
    }
    if (const auto *ref = std::get_if<Expr::VarRef>(&value.node)) {
      const auto *slots = sources_.slots(ref->var);
      if (!slots || slots->empty()) return false;
      for (const auto &slot : *slots)
        for (const auto &origin : *slot.sources) use(origin, slot.shared);
      return true;
    }
    const auto *call = std::get_if<Expr::Call>(&value.node);
    const auto *target = call ? functions_.resolve(*call) : nullptr;
    if (!target || !target->borrows.closure_result) return false;
    for (const auto &origin : target->borrows.origins(0)) {
      auto source = aliases_.place(*call->args.at(origin.parameter));
      if (!source) return false;
      project_path(*source, origin.path);
      source->exact = false;
      const bool shared = target->borrows.reads(origin.parameter) || sources_.read_only(*source);
      use(std::move(*source), shared);
    }
    return true;
  }

public:
  ClosureLoans(const BorrowTargets &targets, const StorageAliases &aliases, LoanSources &sources)
      : functions_(targets), aliases_(aliases), sources_(sources) {}

  bool bind(const nir::Stmt::Let &binding) const {
    return visit(*binding.value, [&](BorrowPlace place, bool shared) {
      sources_.borrow(binding.var, std::move(place), shared);
    });
  }

  void check(const nir::Function &fn, const Expr &value,
             std::vector<frontend::Diagnostic> &diagnostics) const {
    bool invalid = false;
    const bool known = visit(value, [&](BorrowPlace place, bool shared) {
      if (invalid) return;
      if (!shared && sources_.read_only(place)) {
        lifetime_error(diagnostics, "NBL-T182", "mutable capture of shared storage",
                       value.span, fn.span);
        invalid = true;
        return;
      }
      const auto roots = sources_.expand({std::move(place)}, true);
      for (const auto &root : roots) {
        if (sources_.declared_capture(root)) continue;
        lifetime_error(diagnostics, "NBL-T251",
                       "closure outlives captured storage: " + root.path.describe(), value.span, fn.span);
        invalid = true;
        return;
      }
    });
    if (!known)
      lifetime_error(diagnostics, "NBL-T250", "result requires a proven synchronous capture loan",
                     value.span, fn.span);
  }
};

} // namespace nebula::passes::detail
