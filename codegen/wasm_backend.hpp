#pragma once

#include "codegen/wasm_binary.hpp"
#include "nir/ir.hpp"
#include "passes/rep_owner_infer.hpp"

#include <variant>

namespace nebula::codegen::wasm {

// A complete Core 1 module or the first unsupported reachable operation.
// No C++ compiler, linker, host imports, filesystem or subprocesses.
using Emission = std::variant<std::string, Rejection>;
Emission emit(const nir::Program &program, const passes::RepOwnerResult &owners,
              std::string_view root_package);

} // namespace nebula::codegen::wasm
