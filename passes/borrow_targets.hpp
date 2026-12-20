#pragma once

#include "nir/visit.hpp"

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
    std::string field;
    const Function* via = nullptr;
    bool operator==(const Projection&) const = default;
  };

  std::unordered_map<std::string, const Function*> functions_;
  std::unordered_map<const Function*, std::string> fields_;

  static std::optional<Projection> rooted(const Expr& value, nir::VarId input) {
    if (const auto* var = std::get_if<Expr::VarRef>(&value.node); var && var->var == input)
      return Projection{};
    if (const auto* field = std::get_if<Expr::FieldRef>(&value.node); field && field->base_var == input)
      return Projection{field->field};
    return std::nullopt;
  }

  std::optional<Projection> project(const Expr& value, nir::VarId input) const {
    if (const auto* call = std::get_if<Expr::Call>(&value.node)) {
      const auto* target = resolve(*call);
      if (!target || target->borrows.result_sources.size() != 1) return std::nullopt;
      auto path = rooted(*call->args.at(target->borrows.result_sources.front()), input);
      if (path) path->via = target;
      return path;
    }
    if (!value.ty.borrowed_record) return rooted(value, input);
    const auto* record = std::get_if<Expr::Construct>(&value.node);
    if (!record) return std::nullopt;
    const auto& refs = value.ty.borrowed_record->by_ref;
    const Expr* field = nullptr;
    for (std::size_t i = 0; i < refs.size(); ++i) {
      if (!refs[i]) continue;
      if (field) return std::nullopt;
      field = record->args.at(i).get();
    }
    return field ? rooted(*field, input) : std::nullopt;
  }

  std::optional<Projection> common_projection(const Function& fn) const {
    // A single input can supply several independent projections. A
    // path proved for one leaf must never narrow a sibling's borrow.
    if (!fn.body || fn.borrows.result_sources.size() != 1 ||
        fn.borrows.output_groups.size() != 1) return std::nullopt;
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
  explicit BorrowTargets(const nir::Program& program) {
    for (const auto& item : program.items) {
      if (const auto* fn = std::get_if<Function>(&item.node))
        functions_.emplace(nir::function_identity(*fn), fn);
    }
    // Propagate only proven paths. Recursion without a concrete source
    // never enters the worklist and keeps the conservative contract.
    std::unordered_map<const Function*, std::vector<Projection>> dependents;
    std::vector<const Function*> ready;
    for (const auto& [name, fn] : functions_) {
      const auto path = common_projection(*fn);
      if (!path) continue;
      if (path->via) {
        dependents[path->via].push_back({path->field, fn});
      } else {
        fields_.emplace(fn, path->field);
        ready.push_back(fn);
      }
    }
    while (!ready.empty()) {
      const auto* fn = ready.back();
      ready.pop_back();
      const auto it = dependents.find(fn);
      if (it == dependents.end()) continue;
      const auto& suffix = fields_.at(fn);
      for (const auto& [prefix, caller] : it->second) {
        auto path = prefix;
        if (!path.empty() && !suffix.empty()) path += '.';
        fields_.emplace(caller, path + suffix);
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

  const std::string* projection(const Function& fn) const {
    const auto it = fields_.find(&fn);
    return it == fields_.end() ? nullptr : &it->second;
  }
};

} // namespace nebula::passes::detail
