#pragma once

#include "frontend/ast.hpp"
#include "frontend/closure_captures.hpp"
#include "frontend/generic_inference.hpp"
#include "frontend/lifetimes.hpp"
#include "frontend/match_coverage.hpp"
#include "frontend/typed_ast.hpp"

#include <algorithm>
#include <cstddef>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::frontend {

// The stored fields alone determine construction, layout and ownership.
// Views are resolved against the complete set of declarations before any
// expression is checked. Their paths always start at the current receiver.
struct SelfView {
  TField field;
  std::string target;
  std::string storage;
};

struct StructInfo {
  Span span{};
  std::vector<std::string> type_params;
  std::vector<TField> fields;
  std::shared_ptr<const BorrowedRecord> layout;
  std::vector<SelfView> views;

  const SelfView* view(std::string_view name) const {
    for (const auto& entry : views) {
      if (entry.field.name == name) return &entry;
    }
    return nullptr;
  }

  void define(const Struct& st, const auto& resolve, const auto& error) {
    fields.clear();
    views.clear();
    fields.reserve(st.fields.size());
    for (const auto& f : st.fields) {
      const bool nested = layout && !f.type.lifetimes.empty();
      TField field{f.span, f.name, resolve(f.type, &type_params, nested),
                   !f.lifetime.empty(), f.shared};
      if (!f.self_path.empty()) {
        views.push_back({std::move(field), f.self_path, {}});
        continue;
      }
      if (layout && !nested && invalid_record_field(field.ty, field.is_ref))
        error("NBL-T175", "unsupported field type in borrowed record: " + f.name, f.span);
      fields.push_back(std::move(field));
    }
    if (views.empty()) return;
    if (layout) error("NBL-T242", "a self reference requires an owning struct", st.span);
    std::unordered_set<std::string_view> names;
    for (const auto& field : st.fields) {
      if (!names.insert(field.name).second)
        error("NBL-T240", "duplicate field in self-referencing struct: " + field.name, field.span);
    }
  }
};

// A concrete type can enter through a parameter or another declaration
// without a constructor in this module. Defer those checks until all the
// layouts are complete, including definitions in later source units.
class SelfTypeUses {
  std::unordered_set<QualifiedName, QualifiedNameHash> owners_;
  struct Use {
    Ty type;
    Span span;
    bool pinned;
  };
  std::vector<Use> uses_;

public:
  void declare(const QualifiedName& name, const Struct& st) {
    if (std::ranges::any_of(st.fields, [](const Field& f) { return !f.self_path.empty(); }))
      owners_.insert(name);
  }

  void observe(const QualifiedName& name, const std::vector<Ty>& args, Span span) {
    const bool pinned = is_pinned_name(name);
    if (!pinned && !owners_.contains(name)) return;
    for (const auto& arg : args) {
      if (arg.kind != Ty::Kind::TypeParam && !is_copy_scalar(arg)) uses_.push_back({arg, span, pinned});
    }
  }

  void validate(const auto& structs, const auto& enums, const auto& error) {
    for (const auto& [arg, span, pinned] : uses_) {
      if (!layout_contains(arg, structs, enums, [&](const Ty& ty, bool) {
            return pinned ? invalid_storage_component(ty, structs, enums)
                          : invalid_copy(ty, CopyUse::SelfReference);
          })) continue;
      if (pinned)
        error("NBL-T270", "unsupported pinned element type: " + ty_to_string(arg), span);
      else
        error("NBL-T242", "unsupported self-referencing type argument: " + ty_to_string(arg), span);
    }
    uses_.clear();
  }
};

inline const TField* find_struct_field(const StructInfo& info, std::string_view name) {
  for (const auto& field : info.fields) {
    if (field.name == name) return &field;
  }
  return nullptr;
}

inline Ty instantiate_struct_field_type(const Ty& owner, const StructInfo& info, const TField& field) {
  if (info.type_params.empty()) return field.ty;
  const auto bindings = generics::bind_type_params(info.type_params, owner.type_args);
  return generics::substitute_type_params(field.ty, bindings);
}

inline std::string append_field_path(std::string lhs, std::string_view rhs) {
  if (rhs.empty()) return lhs;
  if (!lhs.empty()) lhs.push_back('.');
  lhs += rhs;
  return lhs;
}

// Declarations and uses must agree on nominal identity and on substitution
// at every segment, including a view nested in a generic field.
inline std::optional<Ty> walk_field_path(const Ty& base_ty, const std::string& base_name,
                                        std::string_view path, Span span, const auto& lookup,
                                        const auto& error, const auto& visit,
                                        PatternTypeBudget* budget = nullptr) {
  std::optional<Ty> result;
  std::size_t start = 0;
  while (true) {
    const auto& owner = result ? *result : base_ty;
    if (owner.kind != Ty::Kind::Struct) {
      if (owner.kind != Ty::Kind::Unknown) {
        auto label = base_name;
        if (start != 0) label += "." + std::string(path.substr(0, start - 1));
        error("NBL-T081", "field access on non-struct value: " + label, span);
      }
      return std::nullopt;
    }
    const auto dot = path.find('.', start);
    const auto segment = path.substr(start, dot - start);
    const auto* info = lookup(owner);
    const auto* field = info ? find_struct_field(*info, segment) : nullptr;
    const auto* view = info && !field ? info->view(segment) : nullptr;
    if (view) field = &view->field;
    if (!field) {
      error("NBL-T080", "unknown field: " + owner.name + "." + std::string(segment), span);
      return std::nullopt;
    }
    if (budget && !budget->charge(field->ty, info->type_params, owner.type_args)) {
      error("NBL-T245", "self reference exceeds the projected type limit", span);
      return std::nullopt;
    }
    visit(owner, *field, view);
    result = instantiate_struct_field_type(owner, *info, *field);
    if (dot == std::string_view::npos) return result;
    start = dot + 1;
  }
}

// Each path is a sequence of physical names and dependencies on other
// declarations. Flatten in dependency order, without recursing through
// arbitrary user input or repeatedly expanding a shared prefix.
inline void resolve_self_references(auto& structs, const auto& enums, const auto& error) {
  struct Plan {
    SelfView* view = nullptr;
    std::vector<std::variant<std::string_view, const SelfView*>> steps;
    std::vector<Plan*> users;
    std::size_t waiting = 0;
  };
  std::unordered_map<const SelfView*, Plan> plans;
  std::vector<Plan*> ready;
  const auto lookup = [&](const Ty& ty) -> const StructInfo* {
    if (!ty.qualified_name) return nullptr;
    const auto it = structs.find(*ty.qualified_name);
    return it == structs.end() ? nullptr : &it->second;
  };
  for (auto& [name, info] : structs) {
    if (info.views.empty()) continue;
    for (const auto& field : info.fields) {
      if (layout_contains(field.ty, structs, enums, [](const Ty& ty, bool) {
            return invalid_copy(ty, CopyUse::SelfReference);
          }))
        error("NBL-T242", "unsupported self-referencing storage: " + field.name, field.span);
    }
    auto owner = Ty::Struct(name.local_name, {}, name);
    for (const auto& parameter : info.type_params) owner.type_args.push_back(Ty::TypeParam(parameter));
    for (auto& view : info.views) {
      auto& plan = plans[&view];
      plan.view = &view;
      PatternTypeBudget budget;
      const auto visit = [&](const Ty&, const TField& member, const SelfView* child) {
        if (member.shared && !view.field.shared)
          error("NBL-T244", "cannot upgrade a shared view: " + member.name, view.field.span);
        if (child) {
          plans[child].users.push_back(&plan);
          ++plan.waiting;
          plan.steps.emplace_back(child);
        } else {
          plan.steps.emplace_back(member.name);
        }
      };
      const auto target = walk_field_path(owner, "self", view.target, view.field.span,
                                          lookup, error, visit, &budget);
      if (target && target->kind != Ty::Kind::Unknown && view.field.ty.kind != Ty::Kind::Unknown &&
          !ty_equal(*target, view.field.ty))
        error("NBL-T241", "self reference " + view.field.name + " declares " +
              ty_to_string(view.field.ty) + " but targets " + ty_to_string(*target), view.field.span);
      if (!plan.waiting) ready.push_back(&plan);
    }
  }
  for (std::size_t i = 0; i < ready.size(); ++i) {
    auto& plan = *ready[i];
    auto& path = plan.view->storage;
    std::size_t depth = 0;
    for (const auto& step : plan.steps) {
      const auto* field = std::get_if<std::string_view>(&step);
      const std::string_view piece = field ? *field : std::get<const SelfView*>(step)->storage;
      depth += 1 + static_cast<std::size_t>(std::count(piece.begin(), piece.end(), '.'));
      if (depth > 128 || path.size() + piece.size() + !path.empty() > 65536) {
        error("NBL-T245", "self reference exceeds the storage path limit", plan.view->field.span);
        break;
      }
      path = append_field_path(std::move(path), piece);
    }
    for (auto* user : plan.users) {
      if (--user->waiting == 0) ready.push_back(user);
    }
  }
  for (const auto& [view, plan] : plans) {
    if (plan.waiting) error("NBL-T243", "self reference depends on a cycle", view->field.span);
  }
}

// A temporary receiver must still be evaluated. Rooted access instead
// retains the binding identity and permissions of every previous segment.
inline std::optional<TExpr::FieldRef> take_rooted_field_access(TExpr& base) {
  if (auto* var = std::get_if<TExpr::VarRef>(&base.node))
    return TExpr::FieldRef{std::move(var->name), {}, var->binding_id};
  if (auto* field = std::get_if<TExpr::FieldRef>(&base.node)) return std::move(*field);
  return std::nullopt;
}

inline bool readonly_view(const TExpr& value) {
  const auto* field = std::get_if<TExpr::FieldRef>(&value.node);
  return field && field->readonly_view;
}

// A compound assignment is parsed as an assignment and a synthesized
// read. Compare source names before the read loses its view spelling.
inline bool compound_target_matches(const Stmt::AssignField& assignment) {
  const auto& binary = std::get<Expr::Binary>(assignment.value->node);
  const auto* base = binary.lhs.get();
  std::string_view path = assignment.field;
  while (const auto* field = std::get_if<Expr::Field>(&base->node)) {
    const auto dot = path.rfind('.');
    const bool last = dot == std::string_view::npos;
    if (path.substr(last ? 0 : dot + 1) != field->field) return false;
    path = last ? std::string_view{} : path.substr(0, dot);
    base = field->base.get();
  }
  const auto* name = std::get_if<Expr::Name>(&base->node);
  return path.empty() && name && name->ident == assignment.base;
}

} // namespace nebula::frontend
