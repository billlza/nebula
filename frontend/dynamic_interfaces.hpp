#pragma once

#include "frontend/builtin_types.hpp"
#include "frontend/host_interface.hpp"
#include "frontend/interfaces.hpp"
#include "frontend/typed_builders.hpp"
#include "frontend/value_layout.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <type_traits>
#include <unordered_map>
#include <utility>
#include <vector>

namespace nebula::frontend {

// A dynamic value holds a reachable, copyable implementation or, only for
// @host_interface, a private record of callbacks sharing an owned receiver.
// Keep the sum private: only the typed program receives a definition. Source
// lookup must never expose a way to forge a tag or extract an erased payload.
class DynamicInterfaces {
  using Declaration = Interfaces::Declaration;
  using Conformance = Interfaces::Conformance;
  struct Use {
    Ty type;
    Span site;
    const Declaration* declaration;
    std::optional<std::vector<const Conformance*>> receivers;
    std::map<std::string, TFunctionSig> methods;
  };

  Interfaces& interfaces_;
  bool no_std_;
  bool ready_ = false;
  std::unordered_map<QualifiedName, std::size_t, QualifiedNameHash> indices_;
  std::vector<Use> uses_;

public:
  DynamicInterfaces(Interfaces& interfaces, bool no_std)
      : interfaces_(interfaces), no_std_(no_std) {}

  void finish_declarations() { ready_ = true; }

  bool is_dynamic(const Ty& ty) const {
    return ty.kind == Ty::Kind::Enum && ty.qualified_name &&
           interfaces_.contains(*ty.qualified_name);
  }

  bool uses_host_callbacks() const {
    return std::ranges::any_of(uses_, [](const Use& use) { return use.declaration->host; });
  }

  template <typename ItemType>
  void validate_host_annotations(const ItemType& item, const auto& lookup) const {
    const auto& tags = item.annotations;
    const bool has_interface = std::ranges::find(tags, "host_interface") != tags.end();
    const bool has_export = std::ranges::find(tags, "host_export") != tags.end();
    if (!has_interface && !has_export && std::ranges::find(tags, "host_utf8") != tags.end())
      interfaces_.error_("NBL-T222", "@host_utf8 requires @host_interface or @host_export", item.span);
    if (has_interface) {
      if constexpr (!std::is_same_v<ItemType, Interface>) {
        interfaces_.error_("NBL-T222", "@host_interface is only valid on interfaces", item.span);
      } else if (no_std_) {
        interfaces_.error_("NBL-T197", "host interfaces require the hosted runtime", item.span);
      }
    }
    if (!has_export) return;
    if constexpr (std::is_same_v<ItemType, Function>) {
      const auto* info = lookup(item.name);
      if (!info) return; // Registration diagnosed the invalid declaration.
      const auto& sig = info->sig;
      const auto protocol = host_interface::protocol(tags, "host_export");
      if (!item.is_extern && item.name != "main" &&
          item.type_params.empty() && item.lifetimes.empty() && item.constraints.empty() &&
          item.outlives.empty() && !item.returns_ref && host_interface::valid_tail(sig, protocol) &&
          is_dynamic(sig.params.front()) &&
          interfaces_.declarations_.at(*sig.params.front().qualified_name).host) return;
      interfaces_.error_("NBL-T221", "@host_export requires a defined, synchronous, non-generic "
                         "non-entry function with a by-value dyn<HostInterface> first parameter, "
                         "C scalar arguments and result. Only @host_utf8 may accompany @host_export "
                         "to enable String", item.span);
    } else {
      interfaces_.error_("NBL-T222", "@host_export is only valid on functions", item.span);
    }
  }

  Ty resolve(const Type& syntax, bool probe) {
    if (no_std_) {
      interfaces_.error_("NBL-T197", "dynamic interfaces require the hosted runtime", syntax.span);
      return Ty::Unknown();
    }
    if (!ready_ || syntax.args.size() != 1 || !syntax.args[0].args.empty() ||
        syntax.args[0].callable_ret) {
      interfaces_.error_("NBL-T190", "expected dyn<Interface> outside an interface or implementation signature",
                         syntax.span);
      return Ty::Unknown();
    }

    const auto name = interfaces_.find_name(syntax.args[0]);
    if (!name) return Ty::Unknown();
    if (auto it = indices_.find(*name); it != indices_.end()) return uses_[it->second].type;
    const auto& declaration = interfaces_.declarations_.at(*name);
    if (declaration.parameters.size() != 1) {
      interfaces_.error_("NBL-T190", "dynamic interface requires one type parameter: " +
                         name->display_name(), syntax.span);
      return Ty::Unknown();
    }
    for (const auto& [method, requirement] : declaration.requirements) {
      const auto& sig = requirement.signature;
      if (sig.is_unsafe_callable || std::ranges::find(sig.params_ref, true) != sig.params_ref.end() ||
          sig.params.empty() || !ty_equal(sig.params.front(), Ty::TypeParam(declaration.parameters[0])) ||
          !valid_values(sig, concrete_value)) {
        interfaces_.error_("NBL-T191", "method is not object-safe: " + name->display_name() + "." + method +
                           " requires a safe by-value receiver and concrete value arguments and result",
                           syntax.span);
        return Ty::Unknown();
      }
    }
    if (declaration.implementations.empty() && !declaration.host) {
      interfaces_.error_("NBL-T192", "no implementation of " + name->display_name(), syntax.span);
      return Ty::Unknown();
    }
    Ty type = Ty::Enum("dyn<" + name->local_name + ">", {}, *name);
    if (!probe) {
      indices_.emplace(*name, uses_.size());
      uses_.push_back({type, syntax.span, &declaration, std::nullopt, {}});
    }
    return type;
  }

  void pack(TExpr& out, const Expr::Call& call, std::vector<TExprPtr> args, bool probe,
            const auto& structs, const auto& enums) {
    const auto type = resolve(*call.interface_type, probe);
    if (type.kind == Ty::Kind::Unknown) return;
    if (call.callee != "from" || args.size() != 1) {
      interfaces_.error_("NBL-T194", "expected " + type.name + ".from(value)", call.callee_span);
      return;
    }
    const auto& actual = args.front()->ty;
    if (actual.kind == Ty::Kind::Unknown) return;
    const auto& declaration = interfaces_.declarations_.at(*type.qualified_name);
    if (actual.kind == Ty::Kind::TypeParam && interfaces_.current_ && !interfaces_.instance_) {
      // A constrained body is checked once with abstract types and checked
      // again for each concrete selection. Only the latter enters NIR.
      const auto& bounds = interfaces_.current_->bounds;
      const Interfaces::Bound bound{*type.qualified_name, {actual.name}};
      if (std::ranges::find(bounds, bound) != bounds.end()) {
        out.ty = type;
        out.node = TExpr::Construct{type.name, type.qualified_name, std::nullopt, std::nullopt,
                                    std::move(args)};
        return;
      }
    }
    const auto* selected = Interfaces::lookup(declaration, {actual});
    if (!selected) {
      interfaces_.error_("NBL-T192", "no implementation of " + type.qualified_name->display_name() +
                         " for " + ty_to_string(actual), args.front()->span);
      return;
    }
    if (probe) {
      out.ty = type;
      return;
    }
    auto& use = uses_.at(indices_.at(*type.qualified_name));
    const auto& candidates = receivers(use, structs, enums);
    if (candidates.empty() && !declaration.host) return; // receivers() diagnosed the interface.
    const auto it = std::ranges::find(candidates, selected);
    if (it == candidates.end()) {
      interfaces_.error_("NBL-T193", "dynamic receiver must be an owned value without resources, "
                         "callbacks or nested dynamic values: " + ty_to_string(actual), args.front()->span);
      return;
    }
    const auto index = static_cast<std::uint32_t>(it - candidates.begin());
    out.ty = type;
    out.node = TExpr::Construct{type.name, type.qualified_name, tag(index), index, std::move(args)};
  }

  std::optional<TFunctionSig> method(const Ty& type, const Expr::MethodCall& call, bool probe) {
    const auto& declaration = interfaces_.declarations_.at(*type.qualified_name);
    const auto it = declaration.requirements.find(call.method);
    if (it == declaration.requirements.end()) {
      interfaces_.error_("NBL-T195", "unknown dynamic method: " + type.name + "." + call.method,
                         call.method_span);
      return std::nullopt;
    }
    auto sig = it->second.signature;
    sig.type_params.clear();
    sig.params.front() = type;
    sig.qualified_name = *type.qualified_name;
    sig.qualified_name.local_name += "$dyn." + call.method;
    sig.name = sig.qualified_name.local_name;
    if (!probe) {
      uses_.at(indices_.at(*type.qualified_name)).methods.try_emplace(call.method, sig);
      if (interfaces_.sites_) {
        interfaces_.sites_->push_back({call.method_span, it->second.span, std::nullopt});
      }
    }
    return sig;
  }

  // By this point all fields, variants and method bodies are known, including
  // calls introduced by constrained specializations in other compilation units.
  void emit(std::vector<TProgram>& programs, const auto& structs, const auto& enums) {
    if (uses_.empty()) return;
    const auto crosses_abi = [&](const Ty& ty) {
      return layout_contains(ty, structs, enums, [&](const Ty& part, bool) {
        return is_dynamic(part);
      }, true);
    };
    for (const auto& program : programs) {
      for (const auto& item : program.items) {
        const auto* fn = std::get_if<TFunction>(&item.node);
        if (!fn || !fn->is_extern) continue;
        if (crosses_abi(fn->ret) || std::ranges::any_of(fn->params, [&](const auto& param) {
              return crosses_abi(param.ty);
            })) {
          interfaces_.error_("NBL-T196", "extern ABI cannot carry dynamic interfaces: " + fn->name,
                             fn->span);
        }
      }
    }
    for (auto& use : uses_) {
      const auto& candidates = receivers(use, structs, enums);
      if (candidates.empty() && !use.declaration->host) continue;
      auto& items = programs.at(use.declaration->unit).items;
      const auto& span = use.declaration->span;
      TEnum sum;
      sum.name = use.type.name;
      sum.qualified_name = *use.type.qualified_name;
      sum.span = span;
      for (const auto* candidate : candidates) {
        sum.variants.push_back({span, tag(sum.variants.size()), candidate->arguments.front()});
      }
      if (use.declaration->host) {
        const auto type = host_interface::receiver(use.type);
        items.push_back(TItem{span, host_interface::record(type, span, use.declaration->requirements)});
        sum.variants.push_back({span, host_interface::variant, type});
      }
      items.push_back(TItem{span, std::move(sum)});
      for (const auto& [name, sig] : use.methods) {
        const auto& site = use.declaration->requirements.at(name).span;
        std::optional<TFunction> host;
        if (use.declaration->host)
          host = host_interface::adapter(host_interface::receiver(use.type), name, site, sig);
        auto dispatch = dispatcher(name, sig, site, candidates, host);
        if (host) items.push_back(TItem{site, std::move(*host)});
        items.push_back(TItem{site, std::move(dispatch)});
      }
    }
  }

private:
  static std::string tag(std::size_t index) { return "Receiver" + std::to_string(index); }

  // Signatures are resolved before nominal fields. Reject the erased type
  // even when it is a phantom argument, but defer inspecting field layouts.
  static bool concrete_value(const Ty& ty) {
    if (is_copy_scalar(ty)) return true;
    return (ty.kind == Ty::Kind::Struct || ty.kind == Ty::Kind::Enum) &&
           std::ranges::all_of(ty.type_args, concrete_value);
  }

  static bool valid_values(const TFunctionSig& sig, const auto& accepts) {
    return std::all_of(sig.params.begin() + 1, sig.params.end(), accepts) &&
           (sig.ret.kind == Ty::Kind::Void || accepts(sig.ret));
  }

  bool owned_layout(const Ty& value, const auto& structs, const auto& enums) const {
    if (is_copy_scalar(value)) return true;
    return !layout_contains(value, structs, enums, [&](const Ty& ty, bool in_caller) {
      // Type parameters in generic field declarations belong to that type.
      // Their actual arguments are checked separately by layout_contains.
      if (ty.kind == Ty::Kind::TypeParam) return in_caller;
      if (ty.borrowed_record || ty.kind == Ty::Kind::Callable || is_dynamic(ty)) return true;
      if (!ty.qualified_name) return false;
      const auto& name = *ty.qualified_name;
      return name.package_name == "std" || is_non_constructible_runtime_backed_struct(name) ||
             is_nebula_db_postgres_handle_struct_name(name);
    });
  }

  // Both packing and emission happen after field resolution. Check every
  // requirement here, including uncalled methods on a stored dynamic value.
  const std::vector<const Conformance*>& receivers(Use& use, const auto& structs,
                                                  const auto& enums) const {
    if (use.receivers) return *use.receivers;
    auto& result = use.receivers.emplace();
    const auto owned = [&](const Ty& ty) { return owned_layout(ty, structs, enums); };
    for (const auto& [name, method] : use.declaration->requirements) {
      if (!valid_values(method.signature, owned)) {
        interfaces_.error_("NBL-T191", "method is not object-safe: " + use.type.name + "." + name +
                           " cannot carry resources, callbacks or nested dynamic values", use.site);
        return result;
      }
    }
    for (const auto& candidate : use.declaration->implementations) {
      if (owned(candidate.arguments.front())) {
        result.push_back(&candidate);
      }
    }
    if (result.empty() && !use.declaration->host) {
      interfaces_.error_("NBL-T193", "no owned implementation for " + use.type.name, use.site);
    }
    return result;
  }

  TFunction dispatcher(const std::string& name, const TFunctionSig& signature, Span span,
                       const std::vector<const Conformance*>& candidates,
                       const std::optional<TFunction>& host) const {
    TFunction result;
    result.span = span;
    result.name = signature.name;
    result.qualified_name = signature.qualified_name;
    result.ret = signature.ret;
    LocalBindingId next = 1;
    for (const auto& ty : signature.params) {
      const auto label = "argument" + std::to_string(result.params.size());
      result.params.push_back({span, false, label, ty, next++});
    }
    const auto read = [](const auto& binding) {
      return make_var_ref_expr(binding.name, binding.ty, binding.span, binding.binding_id);
    };
    TExpr::Match match;
    match.subject = read(result.params.front());
    match.exhaustive = true;
    const auto add_arm = [&](const std::string& variant, const Ty& ty, const auto& target) {
      auto arm = std::make_unique<TMatchExprArm>();
      arm->span = span;
      const auto index = static_cast<std::uint32_t>(match.arms.size());
      arm->steps.push_back({MatchTest::Kind::EnumVariant, 0, variant, index, ty, span});
      arm->bindings.push_back({1, {"receiver", ty, span, next++}});

      TExpr::Call call;
      call.callee = target.name;
      call.resolved_callee = target.qualified_name;
      call.args_ref = signature.params_ref;
      call.args.push_back(read(arm->bindings.front().binding));
      for (std::size_t i = 1; i < result.params.size(); ++i) {
        call.args.push_back(read(result.params[i]));
      }
      arm->value = std::make_unique<TExpr>();
      arm->value->span = span;
      arm->value->ty = target.ret;
      arm->value->node = std::move(call);
      match.arms.push_back(std::move(arm));
    };
    for (const auto* candidate : candidates) {
      add_arm(tag(match.arms.size()), candidate->arguments.front(),
              interfaces_.method(*candidate->methods.at(name)));
    }
    if (host) add_arm(host_interface::variant, host->params.front().ty, *host);
    auto value = std::make_unique<TExpr>();
    value->span = span;
    value->ty = result.ret;
    value->node = std::move(match);
    auto& body = result.body.emplace();
    body.span = span;
    if (result.ret.kind == Ty::Kind::Void) {
      auto& statement = body.stmts.emplace_back();
      statement.span = span;
      statement.node = TStmt::ExprStmt{std::move(value)};
    } else {
      body.stmts.push_back(make_return_stmt(std::move(value), span));
    }
    return result;
  }
};

} // namespace nebula::frontend
