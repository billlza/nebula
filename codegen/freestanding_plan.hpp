#pragma once

#include "frontend/diagnostic.hpp"
#include "frontend/runtime_profile.hpp"
#include "nir/ir.hpp"
#include "passes/rep_owner_infer.hpp"

#include <map>
#include <optional>
#include <string>
#include <set>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::codegen {

struct FreestandingEmitOptions {
  std::string target;
  nebula::frontend::PanicPolicy panic_policy = nebula::frontend::PanicPolicy::Abort;
  std::optional<std::string> root_package;
};

namespace freestanding {

inline frontend::Diagnostic make_backend_error(std::string code, std::string message,
                                               frontend::Span span, std::string cause,
                                               std::string impact,
                                               std::vector<std::string> suggestions = {}) {
  frontend::Diagnostic diagnostic;
  diagnostic.severity = frontend::Severity::Error;
  diagnostic.code = std::move(code);
  diagnostic.message = std::move(message);
  diagnostic.span = std::move(span);
  diagnostic.stage = frontend::DiagnosticStage::Build;
  diagnostic.risk = frontend::DiagnosticRisk::High;
  diagnostic.category = "backend";
  diagnostic.cause = std::move(cause);
  diagnostic.impact = std::move(impact);
  diagnostic.suggestions = std::move(suggestions);
  return diagnostic;
}

// The bootstrap and native emitters consume the same closed, checked graph.
// All pointers refer to the input program and are valid only during emission.
struct ValidatedProgram {
  const nir::Function *entry = nullptr;
  std::map<std::string, const nir::Function *> exports;
  std::vector<const nir::Function *> reachable;
  std::set<nir::BinOp> arithmetic_operations;
};

using Validation = std::variant<ValidatedProgram, std::vector<frontend::Diagnostic>>;
Validation validate(const nir::Program &program, const passes::RepOwnerResult &owners,
                    const FreestandingEmitOptions &options);

} // namespace freestanding
} // namespace nebula::codegen
