#pragma once

#include "passes/call_target_resolver.hpp"

#include <optional>
#include <string>

namespace nebula::passes::detail {

inline std::optional<std::string> resolve_call_target(const nir::Expr::Call& call,
                                                      const FunctionCallTargetResolution& resolution) {
  if (call.kind == nebula::nir::CallKind::Direct) return nebula::nir::call_target_identity(call);
  const auto resolved = resolution.resolve(&call);
  if (!resolved.is_known()) return std::nullopt;
  return resolved.callee;
}

} // namespace nebula::passes::detail
