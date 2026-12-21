#pragma once

#include "frontend/builtin_types.hpp"

#include <unordered_set>
#include <vector>

namespace nebula::frontend {

// Never infer ownership from a missing nominal definition. Dynamic
// receivers and native handles may hide storage outside their visible fields.
inline bool owned_component(const Ty& ty, const auto& structs, const auto& enums) {
  if (is_copy_scalar(ty) || ty.kind == Ty::Kind::Void || ty.kind == Ty::Kind::TypeParam) return true;
  if (!ty.qualified_name || ty.borrowed_record) return false;
  const auto& name = *ty.qualified_name;
  if (name.package_name == "std") return matches_std_name(ty.qualified_name, "result", "Result");
  if (ty.kind == Ty::Kind::Enum) return enums.contains(name);
  return ty.kind == Ty::Kind::Struct && structs.contains(name) &&
         !is_non_constructible_runtime_backed_struct(name) && !is_nebula_db_postgres_handle_struct_name(name);
}

// Walk the declared layout as well as explicit type arguments. Visiting each
// nominal definition once also handles a recursive enum containing a callback.
inline bool layout_contains(const Ty& root, const auto& structs, const auto& enums,
                            const auto& matches, bool include_signatures = false) {
  struct Part {
    const Ty* type;
    bool in_caller;
  };
  std::unordered_set<QualifiedName, QualifiedNameHash> seen;
  std::vector<Part> work{{&root, true}};
  while (!work.empty()) {
    const auto [type, in_caller] = work.back();
    work.pop_back();
    if (matches(*type, in_caller)) return true;
    // Type arguments use the caller's names. Field declarations use the
    // definition's own parameters, even if the names happen to coincide.
    for (const auto& arg : type->type_args) work.push_back({&arg, in_caller});
    if (include_signatures && type->callable_ret) {
      for (const auto& param : type->callable_params) work.push_back({&param, in_caller});
      work.push_back({type->callable_ret.get(), in_caller});
    }
    if (!type->qualified_name || !seen.insert(*type->qualified_name).second) continue;
    if (auto it = structs.find(*type->qualified_name); it != structs.end()) {
      for (const auto& field : it->second.fields) work.push_back({&field.ty, false});
    }
    if (auto it = enums.find(*type->qualified_name); it != enums.end()) {
      // A zero-argument tag contributes no stored value. An explicit Void
      // field or type argument is still visited by the paths above.
      for (const auto& variant : it->second.variants) {
        if (variant.payload.kind != Ty::Kind::Void) work.push_back({&variant.payload, false});
      }
    }
  }
  return false;
}

} // namespace nebula::frontend
