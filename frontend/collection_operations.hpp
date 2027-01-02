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

// Keep type checking, borrowing and escape analysis on the same signatures.
// Only the resolved standard-library types can introduce these operations.
class CollectionOperations {
  std::vector<TFunction> vectors_;
  std::vector<TFunction> pins_;
  bool enabled_ = false;

public:
  void declare(const QualifiedName &owner, const Struct &definition, CopyRequirements &copies,
               const auto &install, const auto &report) {
    if (is_joined_name(owner)) {
      if (definition.type_params.size() != 2 || definition.fields.size() != 2 ||
          !definition.lifetimes.empty()) {
        report("NBL-T274", "expected std::task::Joined<A, B> with two fields", definition.span);
        return;
      }
      for (std::size_t i = 0; i < 2; ++i) {
        const auto &field = definition.fields[i];
        if (field.name != (i == 0 ? "first" : "second") ||
            field.type.name != definition.type_params[i] || !field.type.args.empty() ||
            field.shared || !field.lifetime.empty() || !field.self_path.empty()) {
          report("NBL-T274", "invalid ordered join result field", field.span);
          return;
        }
        copies.require(owner, definition.type_params[i], CopyUse::JoinedField);
        copies.require(std_name("task", "join_pair"), i == 0 ? "A" : "B", CopyUse::JoinedField);
      }
      enabled_ = true;
      return;
    }
    const bool vector = is_vector_name(owner);
    const auto &span = definition.span;
    if (definition.type_params.size() != 1 || !definition.fields.empty() ||
        !definition.lifetimes.empty()) {
      report(vector ? "NBL-T273" : "NBL-T270",
             "std::" + owner.module_name + " requires an opaque " + owner.local_name +
                 "<T> declaration",
             span);
      return;
    }
    enabled_ = true;
    const auto use = vector ? CopyUse::VectorElement : CopyUse::PinnedStorage;
    copies.require(owner, definition.type_params.front(), use);
    const auto t = Ty::TypeParam("T");
    const auto vec = std_struct_ty("vec", "Vec", {t});
    const auto add = [&](const char *name, bool shared, std::vector<Ty> params, Ty result) {
      auto &fn = (vector ? vectors_ : pins_).emplace_back();
      fn.span = span;
      fn.name = name;
      fn.qualified_name = std_name(owner.module_name, name);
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
      if (!vector) copies.require(fn.qualified_name, "T", use);
      install(fn.qualified_name, span, std::move(sig));
    };

    if (vector) {
      add("len", true, {vec}, Ty::Int());
      add("is_empty", true, {vec}, Ty::Bool());
      add("get_or", true, {vec, Ty::Int(), t}, t);
      add("at", true, {vec, Ty::Int()}, result_ty(t, Ty::String()));
      add("slice", true, {vec, Ty::Int(), Ty::Int()}, result_ty(vec, Ty::String()));
      add("push", false, {vec, t}, Ty::Void());
      add("set_at", false, {vec, Ty::Int(), t}, result_ty(Ty::Void(), Ty::String()));
      add("pop", false, {vec}, result_ty(t, Ty::String()));
      return;
    }
    const auto pin = std_struct_ty("pin", "Pinned", {t});
    add("pin_at", true, {vec, Ty::Int()}, result_ty(pin, Ty::String()));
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
      if (name.package_name == "std" && !has_storage_requirements(name))
        continue;
      // Vec<Vec<...>> has one storage obligation at the innermost
      // element. Rechecking each suffix would make this walk quadratic.
      if (is_vector_name(name) && type.type_args.size() == 1 &&
          matches_std_name(type.type_args.front().qualified_name, "vec", "Vec"))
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
    if (out.package_name != "std" || (out.module_name != "pin" && out.module_name != "vec"))
      return;
    auto &declarations = out.module_name == "vec" ? vectors_ : pins_;
    for (auto &fn : declarations)
      out.items.push_back(TItem{fn.span, std::move(fn)});
    declarations.clear();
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
      if (fn && fn->is_extern && !is_collection_operation(fn->qualified_name) &&
          (contains(fn->ret) || std::ranges::any_of(fn->params, contains, &TParam::ty)))
        report("NBL-T271", "native declarations cannot carry a pinned owner: " + fn->name,
               fn->span);
    }
  }
}

} // namespace nebula::frontend
