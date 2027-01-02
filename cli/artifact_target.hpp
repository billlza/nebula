#pragma once

#include "boot/protocol_abi_contract.hpp"
#include "cli/cli_shared.hpp"

// Select a backend before resolving inputs, runtime dependencies or tools.
inline bool validate_artifact_target(CliOptions &opt, std::string &err) {
  if (opt.artifact_kind == BuildArtifactKind::Wasm) {
    if (opt.emit_cpp || opt.hosted_runtime_profile_requested ||
        (opt.target_explicit && opt.target != "wasm32-unknown-unknown") ||
        (opt.panic_policy_explicit && opt.panic_policy != PanicPolicy::Trap)) {
      err = "--emit wasm requires wasm32-unknown-unknown, trap policy and no hosted C++ output";
      return false;
    }
    opt.target = "wasm32-unknown-unknown";
    opt.runtime_profile = RuntimeProfile::System;
    opt.no_std = opt.strict_region = true;
    opt.panic_policy = PanicPolicy::Trap;
  } else if (opt.target == "wasm32-unknown-unknown") {
    err = "use build --emit wasm for wasm32-unknown-unknown";
    return false;
  }
  const bool direct = opt.artifact_kind == BuildArtifactKind::NativeObject;
  if (direct || opt.artifact_kind == BuildArtifactKind::FreestandingObject) {
    const std::string prefix = std::string("--emit ") + artifact_kind_name(opt.artifact_kind);
    if (direct && opt.emit_cpp) {
      err = prefix + " does not produce C++ source";
      return false;
    }
    if (!opt.target_explicit) {
      err = prefix + " requires explicit --target x86_64-unknown-none";
      return false;
    }
    if (opt.target != nebula::boot::kUosX86_64TargetTriple) {
      err = prefix + " supports only --target x86_64-unknown-none";
      return false;
    }
    if (!opt.panic_policy_explicit) {
      err = prefix + " requires explicit --panic trap";
      return false;
    }
    if (opt.panic_policy != PanicPolicy::Trap) {
      err = prefix + " supports only --panic trap";
      return false;
    }
    if (opt.hosted_runtime_profile_requested) {
      err = prefix + " conflicts with an explicit hosted runtime profile";
      return false;
    }
    if (!direct && !opt.freestanding_toolchain_root.has_value()) {
      err = prefix + " requires explicit --freestanding-toolchain-root";
      return false;
    }
    opt.runtime_profile = RuntimeProfile::System;
    opt.no_std = true;
    opt.strict_region = true;
  }

  if (opt.artifact_kind != BuildArtifactKind::FreestandingObject &&
      opt.freestanding_toolchain_root.has_value()) {
    err = "--freestanding-toolchain-root requires --emit freestanding-object";
    return false;
  }

  return true;
}
