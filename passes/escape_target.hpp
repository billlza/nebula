#pragma once

#include "passes/call_target_resolver.hpp"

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

inline std::optional<std::string> resolve_call_target(const nir::Expr::Call& call,
                                                      const FunctionCallTargetResolution& resolution) {
  if (call.kind == nebula::nir::CallKind::Direct) return nebula::nir::call_target_identity(call);
  const auto resolved = resolution.resolve(&call);
  if (!resolved.is_known()) return std::nullopt;
  return resolved.callee;
}

} // namespace nebula::passes::detail
