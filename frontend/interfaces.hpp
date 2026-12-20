#pragma once

#include "frontend/generic_inference.hpp"
#include "frontend/host_interface.hpp"
#include "frontend/typed_ast.hpp"

#include <algorithm>
#include <cstddef>
#include <deque>
#include <functional>
#include <map>
#include <optional>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace nebula::frontend {

// Conformance is explicit and unique across the reachable compilation units.
// This table belongs to one typecheck run. Static specialization and explicit
// dynamic packing share the same declarations, coherence and method identities.
class Interfaces {
  friend class DynamicInterfaces;
  using Bindings = std::unordered_map<std::string, Ty>;
  using Error = std::function<void(std::string, std::string, Span)>;
  using Visible = std::function<bool(const QualifiedName&)>;
  using Resolve = std::function<Ty(const Type&)>;
  using Signature = std::function<TFunctionSig(const Function&, const QualifiedName&,
                                                const std::vector<std::string>&)>;

  struct Bound {
    QualifiedName name;
    std::vector<std::string> parameters;
    bool operator==(const Bound&) const = default;
  };
  struct Definition {
    const Function* fn;
    std::size_t unit;
    std::vector<Bound> bounds;
  };
  struct Conformance {
    std::vector<Ty> arguments;
    std::string identity;
    std::unordered_map<std::string, const Function*> methods;
  };
  struct Requirement {
    Span span;
    TFunctionSig signature;
  };
  struct Declaration {
    std::size_t unit = 0;
    Span span{};
    bool host = false;
    std::vector<std::string> parameters;
    std::map<std::string, Requirement> requirements;
    std::vector<Conformance> implementations;
  };

public:
  struct Instance {
    const Function* fn;
    std::size_t unit;
    TFunctionSig signature;
    std::vector<const Conformance*> evidence;
    Bindings bindings;
  };

  Interfaces(Error error, Visible visible, Resolve resolve, Signature signature)
      : error_(std::move(error)), visible_(std::move(visible)), resolve_(std::move(resolve)),
        signature_(std::move(signature)) {}

  bool contains(const QualifiedName& name) const { return declarations_.contains(name); }
  bool visible(const std::string& name) const {
    const auto it = names_.find(name);
    return it != names_.end() && std::ranges::any_of(it->second, visible_);
  }
  bool constrained(const QualifiedName& name) const { return definitions_.contains(name); }
  const TFunctionSig& method(const Function& fn) const { return methods_.at(&fn); }
  const std::deque<Instance>& instances() const { return instances_; }

  void declare(const QualifiedName& name, const Interface& decl, std::size_t unit) {
    const auto protocol = host_interface::protocol(decl.annotations, "host_interface");
    const bool host = protocol != host_interface::Protocol::Invalid;
    if ((!decl.annotations.empty() && !host) || decl.requirements.empty() || decl.type_params.empty() ||
        !valid_parameters(decl.type_params) || !valid_parameters({decl.name})) {
      error_("NBL-T159", "interface requires distinct type parameters and at least one method, "
             "with only @host_interface or @host_interface @host_utf8 allowed: " + decl.name,
             decl.span);
      return;
    }
    auto& entry = declarations_[name];
    entry.host = host;
    entry.unit = unit;
    entry.span = decl.span;
    entry.parameters = decl.type_params;
    names_[decl.name].push_back(name);
    for (const auto& fn : decl.requirements) {
      if (fn.body || !valid_method(fn) || entry.requirements.contains(fn.name)) {
        error_("NBL-T159", "expected a unique synchronous requirement signature: " + fn.name, fn.span);
        continue;
      }
      auto local = name;
      local.local_name += "." + fn.name;
      auto sig = signature_(fn, local, entry.parameters);
      if (host && (entry.parameters.size() != 1 || !host_interface::valid_tail(sig, protocol) ||
                   !ty_equal(sig.params.front(), Ty::TypeParam(entry.parameters.front())))) {
        error_("NBL-T220", "@host_interface requires one type parameter, a safe by-value receiver "
               "and C scalar arguments and result (String requires @host_utf8): " + fn.name,
               fn.span);
      }
      entry.requirements.emplace(fn.name, Requirement{fn.span, std::move(sig)});
    }
  }

  void implement(QualifiedName owner, const Implementation& impl) {
    const auto& syntax = impl.interface_type;
    auto name = find(syntax);
    if (!name) return;
    auto& decl = declarations_.at(*name);
    if (!impl.annotations.empty()) {
      error_("NBL-T159", "implementation blocks cannot have annotations", impl.span);
      return;
    }
    Conformance entry;
    entry.identity = name->display_name() + "<";
    for (const auto& arg : syntax.args) {
      auto type = resolve_(arg);
      if (type.kind == Ty::Kind::Unknown) return;
      if (type.kind == Ty::Kind::Void || type.kind == Ty::Kind::Callable) {
        error_("NBL-T159", "implementation requires a concrete value type", arg.span);
        return;
      }
      if (!entry.arguments.empty()) entry.identity += ",";
      entry.identity += type_identity(type);
      entry.arguments.push_back(std::move(type));
    }
    entry.identity += ">";
    if (lookup(decl, entry.arguments)) {
      error_("NBL-T154", "duplicate implementation of " + entry.identity, impl.span);
      return;
    }
    const auto bindings = generics::bind_type_params(decl.parameters, entry.arguments);
    for (const auto& fn : impl.methods) {
      auto required = decl.requirements.find(fn.name);
      if (!valid_method(fn) || required == decl.requirements.end() ||
          !entry.methods.emplace(fn.name, &fn).second) {
        error_("NBL-T159", "unexpected, duplicate or unsupported implementation method: " + fn.name,
               fn.span);
        continue;
      }
      owner.local_name = entry.identity + "." + fn.name;
      auto actual = signature_(fn, owner, {});
      const auto expected = substitute(required->second.signature, bindings);
      if (actual.is_unsafe_callable != expected.is_unsafe_callable ||
          actual.params_ref != expected.params_ref || !ty_equal(actual.ret, expected.ret) ||
          !std::ranges::equal(actual.params, expected.params, ty_equal)) {
        error_("NBL-T153", "implementation signature, ref or safety mismatch for " + owner.local_name,
               fn.span);
      }
      methods_.emplace(&fn, std::move(actual));
    }
    for (const auto& [method_name, signature] : decl.requirements) {
      if (!entry.methods.contains(method_name)) {
        error_("NBL-T152", "missing required method: " + entry.identity + "." + method_name, impl.span);
      }
    }
    decl.implementations.push_back(std::move(entry));
  }

  void constrain(const QualifiedName& name, const Function& fn, std::size_t unit) {
    Definition definition{&fn, unit, {}};
    if (fn.name == "main" || std::ranges::any_of(fn.annotations, [](const auto& annotation) {
          return annotation == "test" || annotation == "bench" || annotation == "entry";
        })) {
      error_("NBL-T159", "entry functions cannot require interface specialization", fn.span);
      return;
    }
    if (!valid_parameters(fn.type_params)) {
      error_("NBL-T156", "invalid or duplicate constrained type parameter", fn.span);
      return;
    }
    for (const auto& constraint : fn.constraints) {
      const auto& syntax = constraint.interface_type;
      auto target = find(syntax);
      if (!target) continue;
      Bound bound{*target, {}};
      for (const auto& arg : syntax.args) {
        if (arg.callable_ret || !arg.args.empty() ||
            std::ranges::find(fn.type_params, arg.name) == fn.type_params.end()) {
          error_("NBL-T156", "constraints require bare function type parameters", arg.span);
          return;
        }
        bound.parameters.push_back(arg.name);
      }
      if (bound.parameters.empty() || constraint.parameter != bound.parameters.front() ||
          std::ranges::find(definition.bounds, bound) != definition.bounds.end()) {
        error_("NBL-T156", "duplicate constraint or subject differs from first interface argument",
               constraint.span);
        return;
      }
      definition.bounds.push_back(std::move(bound));
    }
    definitions_.emplace(name, std::move(definition));
  }

  // Function bodies are checked sequentially. Recursive instantiations are
  // queued, never checked by re-entering the caller's lexical context.
  void enter(const QualifiedName& name, const Instance* instance, TProgram& program) {
    const auto it = definitions_.find(name);
    current_ = it == definitions_.end() ? nullptr : &it->second;
    instance_ = instance;
    sites_ = &program.interface_sites;
  }
  // A literal inside a specialization still spells parameters using the
  // abstract function's names. Apply the same substitution to its signature.
  TFunctionSig closure_signature(const Function& fn, const QualifiedName& name,
                                 const std::vector<std::string>& params) const {
    if (!instance_) return signature_(fn, name, params);
    return substitute(signature_(fn, name, instance_->fn->type_params), instance_->bindings);
  }

  void leave() {
    current_ = nullptr;
    instance_ = nullptr;
    sites_ = nullptr;
  }

  std::optional<TFunctionSig> requirement(const Expr::Call& call, bool probe) const {
    const auto& syntax = *call.interface_type;
    auto name = find(syntax);
    if (!name) return std::nullopt;
    Bound bound{*name, {}};
    for (const auto& arg : syntax.args) bound.parameters.push_back(arg.name);
    const auto& decl = declarations_.at(*name);
    const auto method_it = decl.requirements.find(call.callee);
    if (current_ && method_it != decl.requirements.end()) {
      const auto& bounds = current_->bounds;
      auto it = std::ranges::find(bounds, bound);
      if (it != bounds.end()) {
        const auto& requirement = method_it->second;
        if (instance_) {
          const auto i = static_cast<std::size_t>(it - bounds.begin());
          const auto& fn = *instance_->evidence.at(i)->methods.at(call.callee);
          if (!probe) sites_->push_back({call.callee_span, requirement.span, fn.span});
          return method(fn);
        }
        if (!probe) sites_->push_back({call.callee_span, requirement.span, std::nullopt});
        Bindings bindings;
        for (std::size_t i = 0; i < decl.parameters.size(); ++i)
          bindings.emplace(decl.parameters[i], Ty::TypeParam(bound.parameters[i]));
        return substitute(requirement.signature, bindings);
      }
    }
    error_("NBL-T157", "requirement is unavailable without a matching constraint: " +
           syntax.name + "." + call.callee, call.callee_span);
    return std::nullopt;
  }

  QualifiedName select(const TFunctionSig& sig, const Bindings& inferred, Span site, bool probe) {
    const auto it = definitions_.find(sig.qualified_name);
    if (it == definitions_.end()) return sig.qualified_name;
    const auto& definition = it->second;
    Bindings concrete;
    std::vector<const Conformance*> evidence;
    auto target = sig.qualified_name;
    for (const auto& bound : definition.bounds) {
      std::vector<Ty> types;
      Bound forwarded{bound.name, {}};
      for (const auto& parameter : bound.parameters) {
        const auto& actual = inferred.at(parameter);
        types.push_back(actual);
        if (actual.kind == Ty::Kind::TypeParam) forwarded.parameters.push_back(actual.name);
        concrete.emplace(parameter, actual);
      }
      if (!instance_ && current_ && forwarded.parameters.size() == types.size() &&
          std::ranges::find(current_->bounds, forwarded) != current_->bounds.end()) continue;
      const auto* selected = lookup(declarations_.at(bound.name), types);
      if (!selected) {
        error_("NBL-T155", "no satisfying implementation of " + bound.name.display_name() +
               " for " + sig.name + " with " + ty_to_string(types.front()), site);
        return sig.qualified_name;
      }
      target.local_name += "$" + selected->identity;
      evidence.push_back(selected);
    }
    if (probe || (current_ && !instance_)) return sig.qualified_name;
    if (!queued_.contains(target)) {
      if (instances_.size() >= 4096) {
        error_("NBL-T159", "constrained specialization limit exceeded", site);
        return sig.qualified_name;
      }
      auto specialized = substitute(sig, concrete);
      specialized.qualified_name = target;
      specialized.name = target.local_name;
      queued_.insert(target);
      instances_.push_back({definition.fn, definition.unit, std::move(specialized),
                            std::move(evidence), std::move(concrete)});
    }
    return target;
  }

private:
  Error error_;
  Visible visible_;
  Resolve resolve_;
  Signature signature_;
  std::unordered_map<QualifiedName, Declaration, QualifiedNameHash> declarations_;
  std::unordered_map<std::string, std::vector<QualifiedName>> names_;
  std::unordered_map<QualifiedName, Definition, QualifiedNameHash> definitions_;
  std::unordered_map<const Function*, TFunctionSig> methods_;
  std::unordered_set<QualifiedName, QualifiedNameHash> queued_;
  std::deque<Instance> instances_;
  const Definition* current_ = nullptr;
  const Instance* instance_ = nullptr;
  std::vector<TInterfaceSite>* sites_ = nullptr;

  static bool valid_parameters(const std::vector<std::string>& parameters) {
    std::unordered_set<std::string> names{"Int", "Float", "Bool", "String", "Void"};
    for (const auto& name : parameters)
      if (!names.insert(name).second) return false;
    return true;
  }

  static bool valid_method(const Function& fn) {
    if (fn.is_async || fn.returns_ref || !fn.lifetimes.empty() || !fn.outlives.empty() ||
        !fn.type_params.empty() || !fn.constraints.empty() ||
        (!fn.annotations.empty() && fn.annotations != std::vector<std::string>{"unsafe"})) return false;
    std::unordered_set<std::string> names;
    for (const auto& p : fn.params)
      if (p.shared || !p.lifetime.empty() || !names.insert(p.name).second || p.type.name == "Void") return false;
    return true;
  }

  static std::string type_identity(const Ty& ty) {
    if (ty.kind == Ty::Kind::Callable) {
      std::string id = ty.is_unsafe_callable ? "UnsafeFn(" : "Fn(";
      for (std::size_t i = 0; i < ty.callable_params.size(); ++i) {
        if (i) id += ",";
        if (ty.callable_params_ref[i]) id += "ref ";
        id += type_identity(ty.callable_params[i]);
      }
      return id + ")->" + type_identity(*ty.callable_ret);
    }
    std::string id = ty.qualified_name ? ty.qualified_name->display_name() : ty.name;
    if (ty.type_args.empty()) return id;
    id += "<";
    for (std::size_t i = 0; i < ty.type_args.size(); ++i) {
      if (i) id += ",";
      id += type_identity(ty.type_args[i]);
    }
    return id + ">";
  }

  std::optional<QualifiedName> find_name(const Type& syntax) const {
    std::optional<QualifiedName> result;
    if (auto it = names_.find(syntax.name); it != names_.end()) {
      for (const auto& name : it->second) {
        if (!visible_(name)) continue;
        if (result) {
          error_("NBL-T150", "ambiguous interface: " + syntax.name, syntax.span);
          return std::nullopt;
        }
        result = name;
      }
    }
    if (!result) {
      error_("NBL-T150", "unknown interface: " + syntax.name, syntax.span);
    }
    return result;
  }

  std::optional<QualifiedName> find(const Type& syntax) const {
    auto result = find_name(syntax);
    if (result && syntax.args.size() != declarations_.at(*result).parameters.size()) {
      error_("NBL-T151", "interface argument count mismatch for " + syntax.name, syntax.span);
      return std::nullopt;
    }
    return result;
  }

  static const Conformance* lookup(const Declaration& decl, const std::vector<Ty>& arguments) {
    for (const auto& candidate : decl.implementations) {
      if (std::ranges::equal(candidate.arguments, arguments, ty_equal)) return &candidate;
    }
    return nullptr;
  }

  static TFunctionSig substitute(TFunctionSig sig, const Bindings& bindings) {
    std::erase_if(sig.type_params, [&](const auto& name) { return bindings.contains(name); });
    for (auto& param : sig.params) param = generics::substitute_type_params(param, bindings);
    sig.ret = generics::substitute_type_params(sig.ret, bindings);
    sig.body_ret = generics::substitute_type_params(sig.body_ret, bindings);
    return sig;
  }
};

} // namespace nebula::frontend
