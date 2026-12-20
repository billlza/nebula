#pragma once

#include "frontend/runtime_profile.hpp"
#include "nir/ir.hpp"
#include "passes/rep_owner_infer.hpp"

#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace nebula::codegen {

using nebula::frontend::PanicPolicy;
using nebula::frontend::RuntimeProfile;

enum class MainMode : std::uint8_t { None, CallMainIfPresent, RunTests, RunBench };

struct EmitOptions {
  MainMode main_mode = MainMode::None;
  bool strict_region = false; // if true, prefer trapping on region-escape sites
  RuntimeProfile runtime_profile = RuntimeProfile::Hosted;
  PanicPolicy panic_policy = PanicPolicy::Abort;
  std::string target = "host";
  bool emit_c_abi_wrappers = false;
  std::optional<std::string> c_abi_export_package;
  // The CLI compiles all Nebula definitions into one executable unit. Keep
  // strong definitions by default for embedders and separate library builds.
  bool single_unit_executable = false;
  // A resolved identity, never a spelling shared by multiple packages.
  std::optional<std::string> benchmark_identity;

  static EmitOptions for_executable() {
    EmitOptions opt;
    opt.main_mode = MainMode::CallMainIfPresent;
    opt.single_unit_executable = true;
    return opt;
  }

  bool may_elide_unused_definitions() const {
    return !emit_c_abi_wrappers &&
           (main_mode == MainMode::RunTests || main_mode == MainMode::RunBench ||
            (single_unit_executable && main_mode == MainMode::CallMainIfPresent));
  }
};

struct CAbiFunction {
  std::string export_name;
  nebula::frontend::QualifiedName qualified_name;
  std::string local_name;
  std::vector<nebula::nir::Param> params;
  nebula::frontend::Ty ret = nebula::frontend::Ty::Void();
  // Only the separate host adapter protocol has a nonempty callback record.
  std::vector<nebula::nir::Field> host_callbacks{};
};

class Backend {
public:
  virtual ~Backend() = default;

  virtual std::string name() const = 0;

  virtual std::string emit_translation_unit(
      const nebula::nir::Program& p,
      const nebula::passes::RepOwnerResult& rep_owner,
      const EmitOptions& opt) const = 0;

  virtual std::vector<CAbiFunction> collect_c_abi_exports(
      const nebula::nir::Program& p,
      std::optional<std::string_view> package_name = std::nullopt) const = 0;

  virtual std::string emit_c_abi_header(
      const nebula::nir::Program& p,
      const std::vector<CAbiFunction>& exports,
      std::string_view header_stem) const = 0;
};

// The C++23 backend is the default and only production backend.
// These are the exact include directives emitted at the start of every hosted
// translation unit. The CLI uses the same list for its pre-compilation
// dependency probe, preventing provenance drift from a duplicated prelude.
std::span<const std::string_view> hosted_cpp_translation_unit_includes();
const Backend& cpp23_backend();
const Backend& default_backend();

} // namespace nebula::codegen
