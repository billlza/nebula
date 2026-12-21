#pragma once

#include "passes/borrow_targets.hpp"
#include "passes/storage_aliases.hpp"
#include "frontend/diagnostic.hpp"
#include "nir/cfg.hpp"

#include <algorithm>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace nebula::passes::detail {

inline void lifetime_error(std::vector<frontend::Diagnostic> &diagnostics, std::string code,
                           std::string message, frontend::Span use, frontend::Span origin) {
  frontend::Diagnostic d;
  d.code = std::move(code);
  d.severity = frontend::Severity::Error;
  d.risk = frontend::DiagnosticRisk::High;
  d.category = "typecheck";
  d.message = std::move(message);
  d.span = use;
  d.related_spans = {origin, use};
  diagnostics.push_back(std::move(d));
}

using LoanPlaces = std::vector<BorrowPlace>;
using LoanOrigins = std::shared_ptr<const LoanPlaces>;

inline LoanOrigins one_origin(BorrowPlace place) {
  return std::make_shared<LoanPlaces>(1, std::move(place));
}

// A slot is one reference leaf. Different leaves in a single record can
// point at unrelated roots, have different permissions and die separately.
struct LoanSlot {
  std::string path;
  bool shared;
  LoanOrigins sources;
  std::vector<nir::NodeId> uses;
  bool binding_only = false;
};

inline bool contains_path(std::string_view parent, std::string_view path) {
  return parent.empty() ||
         (path.starts_with(parent) && (path.size() == parent.size() || path[parent.size()] == '.'));
}

inline void project_path(BorrowPlace &place, std::string_view path) {
  if (path.empty())
    return;
  auto &field = place.path.field;
  if (field)
    field->append(".").append(path);
  else
    field = path;
}

inline bool touches(const LoanSlot &slot, const BorrowPlace &place) {
  const auto &path = place.path.field;
  return !path || contains_path(slot.path, *path) || contains_path(*path, slot.path);
}

class LoanSources {
  using Expr = nir::Expr;
  using VarId = nir::VarId;
  using Slots = std::vector<LoanSlot>;
  using Origins = std::vector<LoanOrigins>;
  const nir::Function &function_;
  const BorrowTargets &functions_;
  const StorageAliases &aliases_;
  std::vector<frontend::Diagnostic> &diagnostics_;
  std::unordered_map<VarId, Slots> loans_;
  std::unordered_set<VarId> readonly_;
  std::unordered_set<VarId> frame_values_;
  std::unordered_map<VarId, const frontend::BorrowedRecord *> records_;

  // Exact summaries may further narrow a contract on a whole parameter.
  // For a field contract, the field already belongs to the caller's path.
  Origins returned(const Expr::Call &call) const {
    const auto *target = functions_.resolve(call);
    if (!target || !target->borrows.returns_loan())
      return {};
    const auto &contract = target->borrows;
    const auto *fields = functions_.projections(*target);
    if (fields) {
      const auto& arg = *call.args.at(contract.result_sources.front());
      auto base = aliases_.place(arg);
      if (!base) return {};
      Origins result;
      result.reserve(fields->size());
      for (const auto& path : *fields) {
        auto leaf = *base;
        project_path(leaf, path);
        result.push_back(one_origin(std::move(leaf)));
      }
      return result;
    }
    Origins groups;
    groups.reserve(contract.groups.size());
    for (const auto &group : contract.groups) {
      auto sources = std::make_shared<LoanPlaces>();
      sources->reserve(group.size());
      for (const auto &origin : group) {
        auto place = aliases_.place(*call.args.at(origin.parameter));
        if (!place)
          return {};
        project_path(*place, origin.path);
        place->exact = false;
        sources->push_back(std::move(*place));
      }
      groups.push_back(std::move(sources));
    }
    Origins result;
    result.reserve(contract.output_groups.size());
    for (auto index : contract.output_groups)
      result.push_back(groups.at(index));
    return result;
  }

  Origins sources(const Expr &value) const {
    if (const auto *call = std::get_if<Expr::Call>(&value.node))
      return returned(*call);
    const auto *layout = value.ty.borrowed_record.get();
    if (const auto place = aliases_.place(value)) {
      if (!layout)
        return {one_origin(*place)};
      Origins result;
      for (const auto &slot : layout->slots) {
        auto leaf = *place;
        project_path(leaf, slot.path);
        result.push_back(one_origin(std::move(leaf)));
      }
      return result;
    }
    const auto *init = std::get_if<Expr::Construct>(&value.node);
    if (!init || !layout)
      return {};
    Origins result;
    for (std::size_t i = 0; i < init->args.size(); ++i) {
      const auto &arg = *init->args[i];
      if (layout->by_ref.at(i)) {
        auto place = aliases_.place(arg);
        if (!place) {
          lifetime_error(diagnostics_, "NBL-T176", "ref field requires a rooted place", arg.span,
                         value.span);
          return {};
        }
        result.push_back(one_origin(std::move(*place)));
      } else if (arg.ty.borrowed_record) {
        auto child = sources(arg);
        if (child.empty())
          return {};
        for (auto &part : child)
          result.push_back(std::move(part));
      }
    }
    return result;
  }

  bool valid_input(const BorrowPlace &source, std::size_t output) const {
    return std::ranges::any_of(function_.borrows.origins(output), [&](const auto &origin) {
      return function_.params.at(origin.parameter).var == source.base_var &&
             (origin.path.empty() ||
              (source.path.field && contains_path(origin.path, *source.path.field)));
    });
  }

public:
  LoanSources(const nir::Function &fn, const BorrowTargets &targets, const StorageAliases &aliases,
              std::vector<frontend::Diagnostic> &diagnostics)
      : function_(fn), functions_(targets), aliases_(aliases), diagnostics_(diagnostics) {
    for (const auto &p : fn.params) {
      if (!p.is_ref)
        owned_value(p.var, p.ty);
      if (p.shared)
        readonly_.insert(p.var);
      if (p.ty.borrowed_record)
        records_.emplace(p.var, p.ty.borrowed_record.get());
    }
  }

  bool declared_capture(const BorrowPlace &root) const { return valid_input(root, 0); }

  void owned_value(VarId id, const frontend::Ty& ty) {
    if (function_.is_async && frontend::is_copy_scalar(ty)) frame_values_.insert(id);
  }

  void borrow(VarId id, BorrowPlace place, bool shared) {
    loans_[id].push_back({{}, shared, one_origin(std::move(place)), {}});
  }

  void borrow_environment(VarId id, VarId callee, const std::string& name) {
    auto& slots = loans_[id];
    bool shared = true;
    for (const auto& loan : loans_.at(callee)) {
      slots.push_back({{}, loan.shared, loan.sources, {}});
      shared &= loan.shared;
    }
    slots.push_back({{}, shared, one_origin({callee, {name, std::nullopt}}), {}, true});
  }

  bool bounded_across_suspend(const LoanSlot& slot, bool shared_local) const {
    // A shared reborrow of a scalar owned by this coroutine cannot
    // outlive the frame. An external loan needs its caller's contract.
    if (!function_.borrows.scoped_async && !shared_local) return false;
    const auto roots = expand(*slot.sources, true);
    return !roots.empty() && std::ranges::all_of(roots, [&](const auto& root) {
      if (shared_local && !root.path.field && frame_values_.contains(root.base_var)) return true;
      return function_.borrows.scoped_async && std::ranges::any_of(function_.borrows.bounded, [&](auto i) {
        return function_.params.at(i).var == root.base_var;
      });
    });
  }

  Slots *slots(VarId id) {
    const auto found = loans_.find(id);
    return found == loans_.end() ? nullptr : &found->second;
  }

  bool borrowed(VarId var) const {
    return loans_.contains(var) || std::ranges::any_of(function_.params, [&](const auto& p) {
      return p.var == var && p.is_ref;
    });
  }

  bool read_only(const BorrowPlace &place) const {
    if (readonly_.contains(place.base_var))
      return true;
    const auto layout = records_.find(place.base_var);
    if (!place.path.field || layout == records_.end())
      return false;
    return std::ranges::any_of(layout->second->readonly_paths, [&](const auto &path) {
      return contains_path(path, *place.path.field);
    });
  }

  // Only declarations keep edges. Expand on demand and coalesce a
  // convergent reborrow at its binding and projection, never by name.
  LoanPlaces expand(const LoanPlaces &direct, bool roots_only = false) const {
    LoanPlaces pending = direct;
    LoanPlaces result;
    std::set<std::tuple<VarId, std::optional<std::string>, bool>> visited;
    while (!pending.empty()) {
      auto current = std::move(pending.back());
      pending.pop_back();
      const auto local = loans_.find(current.base_var);
      if (local == loans_.end()) {
        result.push_back(std::move(current));
        continue;
      }
      const auto &field = current.path.field;
      if (!visited.emplace(current.base_var, field, current.exact).second)
        continue;
      bool followed = false;
      for (const auto &slot : local->second) {
        if (!touches(slot, current))
          continue;
        const bool selects_leaf = slot.path.empty() || (field && contains_path(slot.path, *field));
        if (!selects_leaf && roots_only)
          continue;
        followed = true;
        for (auto parent : *slot.sources) {
          if (parent.exact && field && selects_leaf && field->size() > slot.path.size()) {
            auto suffix = std::string_view(*field);
            if (!slot.path.empty())
              suffix.remove_prefix(slot.path.size() + 1);
            project_path(parent, suffix);
          }
          parent.exact &= selects_leaf && current.exact;
          pending.push_back(std::move(parent));
        }
      }
      // An owned scalar inside a local record remains a local root.
      if (!roots_only || !followed)
        result.push_back(std::move(current));
    }
    return result;
  }

  bool shared_call(const Expr &value) const {
    const auto *call = std::get_if<Expr::Call>(&value.node);
    const auto *target = call ? functions_.resolve(*call) : nullptr;
    return target && target->borrows.shared_result;
  }

  void declare(const nir::CfgNode &node, const nir::Stmt::Let &binding) {
    if (binding.shared)
      readonly_.insert(binding.var);
    if (binding.ty.borrowed_record)
      records_.emplace(binding.var, binding.ty.borrowed_record.get());
    // A read-only view of a record borrows the wrapper itself, including
    // its owned fields. Do not materialize a copy or extend a temporary.
    if (binding.shared && binding.ty.borrowed_record) {
      if (auto place = aliases_.place(*binding.value))
        loans_[binding.var].push_back({{}, true, one_origin(std::move(*place)), {}});
      return;
    }
    auto origins = sources(*binding.value);
    const auto *layout = binding.ty.borrowed_record.get();
    if (origins.empty() || origins.size() != (layout ? layout->slots.size() : 1)) {
      if (!layout || std::holds_alternative<Expr::Call>(binding.value->node))
        lifetime_error(diagnostics_, layout ? "NBL-T178" : "NBL-T165",
                       layout ? "callee does not declare a record lifetime"
                              : "let ref requires a place or a borrowed result",
                       binding.value->span, node.stmt->span);
      return;
    }
    if (binding.is_ref && !binding.shared && shared_call(*binding.value))
      lifetime_error(diagnostics_, "NBL-T182", "cannot upgrade a shared result to mutable",
                     binding.value->span, node.stmt->span);
    auto &slots = loans_[binding.var];
    slots.reserve(origins.size());
    for (std::size_t i = 0; i < origins.size(); ++i) {
      if (layout) {
        const auto &slot = layout->slots[i];
        slots.push_back({slot.path, slot.shared, std::move(origins[i]), {}});
      } else {
        slots.push_back({{}, binding.shared, std::move(origins[i]), {}});
      }
    }
  }

  void check_return(const Expr &value) const {
    const auto &contract = function_.borrows;
    auto result = sources(value);
    if (result.size() != contract.output_groups.size()) {
      lifetime_error(diagnostics_, "NBL-T166", "result needs a source for each declared loan",
                     value.span, function_.span);
      return;
    }
    for (std::size_t i = 0; i < result.size(); ++i) {
      const bool shared = contract.record_result ? function_.ret.borrowed_record->slots.at(i).shared
                                                 : contract.shared_result;
      if (!shared && (shared_call(value) || std::ranges::any_of(*result[i], [&](const auto &place) {
                        return read_only(place);
                      }))) {
        lifetime_error(diagnostics_, "NBL-T182", "cannot return a mutable loan from shared storage",
                       value.span, function_.span);
        return;
      }
      const auto roots = expand(*result[i], true);
      for (const auto &root : roots) {
        if (valid_input(root, i))
          continue;
        const auto label =
          contract.record_result ? function_.ret.borrowed_record->slots.at(i).path : "ref";
        lifetime_error(diagnostics_, "NBL-T166",
                       label + " result outlives its source: " + root.path.describe(), value.span,
                       function_.span);
        return;
      }
    }
  }
};

} // namespace nebula::passes::detail
