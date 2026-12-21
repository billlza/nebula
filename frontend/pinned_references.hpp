#pragma once

#include "frontend/closure_captures.hpp"
#include "frontend/generic_inference.hpp"

#include <algorithm>
#include <cstddef>
#include <string>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::frontend {

// Record a single signature for the type checker and for the downstream
// loan and escape passes. Unlike a source extern, these four declarations
// have compiler-known reference modes and always lower to the hosted runtime.
class PinnedOperations {
  std::vector<TFunction> declarations_;
  bool enabled_ = false;

public:
  void declare(const Struct &definition, CopyRequirements &copies, const auto &install,
               const auto &report) {
    const auto &span = definition.span;
    if (definition.type_params.size() != 1 || !definition.fields.empty() ||
        !definition.lifetimes.empty()) {
      report("NBL-T270", "std::pin requires an opaque Pinned<T> declaration", span);
      return;
    }
    enabled_ = true;
    copies.require(std_name("pin", "Pinned"), definition.type_params.front(),
                   CopyUse::PinnedStorage);
    const auto t = Ty::TypeParam("T");
    const auto pin = std_struct_ty("pin", "Pinned", {t});
    const auto add = [&](const char *name, bool shared, std::vector<Ty> params, Ty result) {
      auto &fn = declarations_.emplace_back();
      fn.span = span;
      fn.name = name;
      fn.qualified_name = std_name("pin", name);
      fn.type_params = {"T"};
      fn.is_extern = true;
      fn.ret = std::move(result);
      fn.annotations = {"returns_fresh"};
      if (shared) {
        fn.borrows.shared_inputs.resize(params.size());
        fn.borrows.shared_inputs.front() = true;
      }
      TFunctionSig sig;
      sig.name = fn.name;
      sig.qualified_name = fn.qualified_name;
      sig.type_params = fn.type_params;
      sig.borrows = fn.borrows;
      sig.ret = sig.body_ret = fn.ret;
      LocalBindingId next = 1;
      for (std::size_t i = 0; i < params.size(); ++i) {
        const auto index = std::to_string(i);
        fn.annotations.push_back("param" + index + "_noescape");
        fn.params.push_back({span, i == 0, "arg" + index, params[i], next++, i == 0 && shared});
        sig.params_ref.push_back(i == 0);
      }
      sig.params = std::move(params);
      copies.require(fn.qualified_name, "T", CopyUse::PinnedStorage);
      install(fn.qualified_name, span, std::move(sig));
    };

    add("pin_at", true, {std_struct_ty("vec", "Vec", {t}), Ty::Int()},
        result_ty(pin, Ty::String()));
    add("pin_read", true, {pin}, t);
    add("pin_write", false, {pin, t}, Ty::Void());
    add("pin_select", false, {pin, Ty::Int()}, result_ty(Ty::Void(), Ty::String()));
  }

  // The operations alone do not cover a function that only returns Err,
  // or an enum constructor choosing a different variant. A type application
  // propagates the same element obligation as a generic call. Register the
  // edges once, without expanding nominal fields through recursive layouts.
  void link(const QualifiedName &owner, const Ty &root, const Span &span, const auto &structs,
            const auto &enums, CopyRequirements &copies) const {
    if (!enabled_ || (root.type_args.empty() && !root.callable_ret))
      return;
    std::vector<const Ty *> pending{&root};
    while (!pending.empty()) {
      const auto &type = *pending.back();
      pending.pop_back();
      if (type.callable_ret) {
        pending.push_back(type.callable_ret.get());
        for (const auto &param : type.callable_params)
          pending.push_back(&param);
      }
      for (const auto &arg : type.type_args)
        pending.push_back(&arg);
      if (type.type_args.empty() || !type.qualified_name)
        continue;
      const auto &name = *type.qualified_name;
      if (name.package_name == "std" && !is_pinned_name(name))
        continue;
      const auto bind = [&](const auto &table) {
        if (const auto it = table.find(name); it != table.end()) {
          auto args = generics::bind_type_params(it->second.type_params, type.type_args);
          copies.record_call(owner, name, std::move(args), span);
        }
      };
      if (type.kind == Ty::Kind::Struct)
        bind(structs);
      if (type.kind == Ty::Kind::Enum)
        bind(enums);
    }
  }

  void link_fields(const auto &structs, const auto &enums, CopyRequirements &copies) const {
    if (!enabled_)
      return;
    for (const auto &[owner, info] : structs) {
      for (const auto &field : info.fields)
        link(owner, field.ty, field.span, structs, enums, copies);
    }
    for (const auto &[owner, info] : enums) {
      for (const auto &tag : info.variants)
        link(owner, tag.payload, tag.span, structs, enums, copies);
    }
  }

  void emit(TProgram &out) {
    if (out.package_name != "std" || out.module_name != "pin")
      return;
    for (auto &fn : declarations_)
      out.items.push_back(TItem{fn.span, std::move(fn)});
    declarations_.clear();
  }
};

// A native declaration could otherwise manufacture an owner or keep the
// pointer behind a nested field or callback beyond the end of the borrow.
inline void check_pinned_externs(const auto &programs, const auto &structs, const auto &enums,
                                 const auto &report) {
  if (!structs.contains(std_name("pin", "Pinned")))
    return;
  const auto contains = [&](const Ty &type) {
    return layout_contains(
      type, structs, enums,
      [](const Ty &part, bool) {
        return part.qualified_name && is_pinned_name(*part.qualified_name);
      },
      true);
  };
  for (const auto &program : programs) {
    for (const auto &item : program.items) {
      const auto *fn = std::get_if<TFunction>(&item.node);
      if (fn && fn->is_extern && !is_pinned_operation(fn->qualified_name) &&
          (contains(fn->ret) || std::ranges::any_of(fn->params, contains, &TParam::ty)))
        report("NBL-T271", "native declarations cannot carry a pinned owner: " + fn->name,
               fn->span);
    }
  }
}

} // namespace nebula::frontend
