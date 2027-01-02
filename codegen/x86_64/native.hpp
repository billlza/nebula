#pragma once

#include "codegen/freestanding_plan.hpp"

#include <cstdint>

namespace nebula::codegen::x86_64 {

struct Emission {
  std::vector<std::uint8_t> bytes;
  std::vector<frontend::Diagnostic> diagnostics;
  std::vector<std::string> exports;
};

Emission emit(const nir::Program &program, const passes::RepOwnerResult &owners,
              const FreestandingEmitOptions &options);

} // namespace nebula::codegen::x86_64
