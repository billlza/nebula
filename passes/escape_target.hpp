#pragma once

#include "passes/call_target_resolver.hpp"
#include "nir/runtime_ops.hpp"

#include <algorithm>
#include <optional>
#include <string>

namespace nebula::passes::detail {

// Only the generated synchronous provider bridge has this value-only
// contract. UTF-8 views expire on return and the sink owns its copy.
// User callbacks and unresolved native calls keep their ordinary summary.
inline bool host_value_call(const nir::Expr::Call& call, const frontend::Ty& result) {
  return call.host_callback && call.kind == nir::CallKind::Indirect &&
         call.args_ref.size() == call.args.size() &&
         (result.kind == frontend::Ty::Kind::Void || frontend::is_copy_scalar(result)) &&
         std::ranges::none_of(call.args_ref, [](bool ref) { return ref; }) &&
         std::ranges::all_of(call.args, [](const auto& arg) { return frontend::is_copy_scalar(arg->ty); });
}

// Only a proved owned capture severs provenance. Always evaluate its
// operand first so effects cannot be hidden by copying the result.
inline void add_dependencies(auto& deps, const nir::Expr::Closure& closure, const auto& evaluate) {
  for (std::size_t i = 0; i < closure.captures.size(); ++i) {
    const auto source = evaluate(*closure.captures[i]);
    if (!takes_owned_copy(closure.mode(i))) deps.join(source);
  }
}

inline void add_dependencies(auto& deps, const nir::Expr::Construct& init, const auto& evaluate) {
  for (const auto& arg : init.args) deps.join(evaluate(*arg));
}

// join_pair exposes both results. In a side-effect join only the
// second result can carry dependencies back to the caller.
inline auto join_dependencies(const nir::Expr::Call& call, const auto& dependencies) {
  auto result = dependencies.back();
  if (nir::is_direct_std_call(call, "task", "join_pair")) result.join(dependencies.front());
  return result;
}

inline std::optional<std::string> resolve_call_target(const nir::Expr::Call& call,
                                                      const FunctionCallTargetResolution& resolution) {
  if (call.kind == nebula::nir::CallKind::Direct) return nebula::nir::call_target_identity(call);
  const auto resolved = resolution.resolve(&call);
  if (!resolved.is_known()) return std::nullopt;
  return resolved.callee;
}

} // namespace nebula::passes::detail
