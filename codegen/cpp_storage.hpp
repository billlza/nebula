#pragma once

#include "codegen/symbol_names.hpp"
#include "passes/return_storage.hpp"

#include <string>
#include <unordered_set>
#include <vector>

namespace nebula::codegen::detail {

// A named object's representation is fixed at its declaration. The short-lived
// result of an effectful match is a value too, but a returning arm may bypass
// its initialization entirely. Keep that distinction local to C++ emission.
class FunctionStorage {
  const passes::RepOwnerResult& program_;
  const passes::FuncRepOwner* function_;
  std::unordered_set<nir::VarId> deferred_;

public:
  FunctionStorage(const passes::RepOwnerResult& program, const nir::Function& fn,
                  const std::string& identity)
      : program_(program), function_(program.find(identity)),
        returned(function_ ? function_->returned : passes::detail::local_return_storage(fn, nullptr)) {}

  const passes::StorageDecision returned;

  const passes::StorageDecision* local(nir::VarId id) const {
    return function_ ? function_->local(id) : nullptr;
  }

  bool pointer(nir::VarId id) const {
    const auto* binding = local(id);
    return binding && binding->rep != passes::RepKind::Stack;
  }

  bool can_call_directly(nir::VarId id, const std::string& target) const {
    const auto* callee = program_.has_heap_returns ? program_.find(target) : nullptr;
    return !callee || callee->returned.rep != passes::RepKind::Heap ||
           (function_ && function_->direct_results.contains(id));
  }

  passes::StorageDecision expression(const nir::Expr& e, const std::vector<std::string>& regions) const {
    using nir::Expr;
    if (!passes::detail::can_have_owner(e.ty)) return {};
    if (const auto* var = std::get_if<Expr::VarRef>(&e.node)) {
      if (const auto* binding = local(var->var)) return *binding;
    } else if (const auto* prefix = std::get_if<Expr::Prefix>(&e.node)) {
      return passes::detail::constructor_storage(prefix->kind);
    } else if (const auto* call = std::get_if<Expr::Call>(&e.node); call && program_.has_heap_returns) {
      if (const auto* result = passes::detail::call_storage(program_, function_, *call)) return *result;
    } else if (!regions.empty() && std::holds_alternative<Expr::Construct>(e.node)) {
      return {passes::RepKind::Region, passes::OwnerKind::None, regions.back()};
    }
    return {};
  }

  void defer(nir::VarId id) { deferred_.insert(id); }

  bool deferred(nir::VarId id) const { return !deferred_.empty() && deferred_.contains(id); }

  std::string read(nir::VarId id, const std::string& name) const {
    auto local = cpp_local_name(id, name);
    if (deferred(id)) local += ".value()";
    return local;
  }
};

} // namespace nebula::codegen::detail
