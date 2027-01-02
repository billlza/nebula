#pragma once

#include "codegen/freestanding_plan.hpp"

namespace nebula::codegen {

struct FreestandingCppEmission {
  std::optional<std::string> translation_unit;
  std::vector<nebula::frontend::Diagnostic> diagnostics;
  std::vector<std::string> exports;

  [[nodiscard]] bool ok() const { return translation_unit.has_value() && diagnostics.empty(); }
};

// Emit the deliberately small, freestanding C++ bootstrap subset used by the
// x86_64 object gate. This does not use hosted cpp_type/runtime lowering.
FreestandingCppEmission emit_freestanding_cpp(const nebula::nir::Program &program,
                                              const nebula::passes::RepOwnerResult &rep_owner,
                                              const FreestandingEmitOptions &options);

} // namespace nebula::codegen
