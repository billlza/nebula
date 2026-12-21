#pragma once

#include "nir/visit.hpp"
#include "passes/callback_uses.hpp"
#include "passes/thread_loans.hpp"

#include <optional>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace nebula::passes::detail {

// Summaries are scoped to one checked program and keyed by the resolved
// package + module + function identity. A refinement is valid only when
// every return agrees. Otherwise keep the entire declared input loan.
class BorrowTargets {
  using Function = nir::Function;
  using Expr = nir::Expr;
  struct Projection {
    std::vector<std::string> fields;
    const Function* via = nullptr;
    bool operator==(const Projection&) const = default;
  };

  std::unordered_map<std::string, const Function*> functions_;
  std::unordered_map<const Function*, std::vector<std::string>> fields_;
  CallbackUses callbacks_;
  const nir::Program& program_;
  mutable std::optional<ThreadLoans> threads_;

  static bool rooted(const Expr& value, nir::VarId input, Projection& paths) {
    if (const auto* var = std::get_if<Expr::VarRef>(&value.node); var && var->var == input) {
      paths.fields.emplace_back();
      return true;
    }
    if (const auto* field = std::get_if<Expr::FieldRef>(&value.node); field && field->base_var == input) {
      paths.fields.push_back(field->field);
      return true;
    }
    return false;
  }

  // Match the record layout's depth-first leaf order. A link to another
  // record is one reference, an inline record contributes all its leaves.
  static bool project_record(const Expr& value, nir::VarId input, Projection& paths) {
    const auto* init = std::get_if<Expr::Construct>(&value.node);
    if (!init) return false;
    const auto& refs = value.ty.borrowed_record->by_ref;
    for (std::size_t i = 0; i < refs.size(); ++i) {
      const auto& arg = *init->args.at(i);
      if (refs[i]) {
        if (!rooted(arg, input, paths)) return false;
      } else if (arg.ty.borrowed_record && !project_record(arg, input, paths)) {
        return false;
      }
    }
    return true;
  }

  std::optional<Projection> project(const Expr& value, nir::VarId input) const {
    Projection paths;
    if (const auto* call = std::get_if<Expr::Call>(&value.node)) {
      const auto* target = resolve(*call);
      if (!target || target->borrows.result_sources.size() != 1 ||
          !rooted(*call->args.at(target->borrows.result_sources.front()), input, paths))
        return std::nullopt;
      paths.via = target;
    } else if (value.ty.borrowed_record) {
      if (!project_record(value, input, paths)) return std::nullopt;
    } else if (!rooted(value, input, paths)) return std::nullopt;
    return paths;
  }

  std::optional<Projection> common_projection(const Function& fn) const {
    if (!fn.body || fn.borrows.result_sources.size() != 1) return std::nullopt;
    const auto input = fn.params.at(fn.borrows.result_sources.front()).var;
    std::optional<Projection> path;
    std::vector<const nir::Block*> pending{&*fn.body};
    while (!pending.empty()) {
      const auto& block = *pending.back();
      pending.pop_back();
      for (const auto& stmt : block.stmts) {
        if (const auto* ret = std::get_if<nir::Stmt::Return>(&stmt.node)) {
          if (!ret->value) return std::nullopt;
          auto next = project(*ret->value, input);
          if (!next || (path && *path != *next)) return std::nullopt;
          path = std::move(next);
        } else {
          nir::visit_statement_parts(stmt, [](const Expr&) {},
                                     [&](const nir::Block& nested) { pending.push_back(&nested); });
        }
      }
    }
    return path;
  }

public:
  explicit BorrowTargets(const nir::Program& program) : program_(program) {
    bool borrowing_closures = false;
    for (const auto& item : program.items) {
      if (const auto* fn = std::get_if<Function>(&item.node)) {
        functions_.emplace(nir::function_identity(*fn), fn);
        if (!fn->borrows.bounded.empty() && fn->name.starts_with("$closure")) borrowing_closures = true;
      }
    }
    if (borrowing_closures)
      callbacks_.analyze(program, [&](const Expr::Call& call) { return resolve(call); });
    // Propagate only proven paths. Recursion without a concrete source
    // never enters the worklist and keeps the conservative contract.
    std::unordered_map<const Function*, std::vector<Projection>> dependents;
    std::vector<const Function*> ready;
    for (const auto& [name, fn] : functions_) {
      const auto path = common_projection(*fn);
      if (!path) continue;
      if (path->via) {
        dependents[path->via].push_back({path->fields, fn});
      } else {
        if (path->fields.size() != fn->borrows.output_groups.size()) continue;
        fields_.emplace(fn, path->fields);
        ready.push_back(fn);
      }
    }
    while (!ready.empty()) {
      const auto* fn = ready.back();
      ready.pop_back();
      const auto it = dependents.find(fn);
      if (it == dependents.end()) continue;
      const auto& suffixes = fields_.at(fn);
      for (const auto& [prefix, caller] : it->second) {
        if (suffixes.size() != caller->borrows.output_groups.size()) continue;
        auto& result = fields_[caller];
        result.reserve(suffixes.size());
        for (const auto& suffix : suffixes) {
          auto path = prefix.front();
          if (!path.empty() && !suffix.empty()) path += '.';
          result.push_back(path + suffix);
        }
        ready.push_back(caller);
      }
    }
  }

  const Function* lookup(const std::string& identity) const {
    const auto it = functions_.find(identity);
    return it == functions_.end() ? nullptr : it->second;
  }

  const Function* resolve(const Expr::Call& call) const {
    return call.kind == nir::CallKind::Direct ? lookup(nir::call_target_identity(call)) : nullptr;
  }

  std::optional<ThreadLoans::Issue> thread_issue(const Function& worker, const Expr::Call& call) const {
    if (!threads_) threads_.emplace(program_);
    return threads_->check(worker, call, [&](const auto& nested) { return resolve(nested); });
  }

  bool calls_only(const Function& fn, std::size_t i) const {
    return i < fn.params.size() && callbacks_.contains(fn.params[i]);
  }

  const std::vector<std::string>* projections(const Function& fn) const {
    const auto it = fields_.find(&fn);
    return it == fields_.end() ? nullptr : &it->second;
  }
};

} // namespace nebula::passes::detail
