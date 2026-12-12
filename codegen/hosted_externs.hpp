#pragma once

#include "nir/ir.hpp"

#include <algorithm>
#include <string_view>
#include <unordered_set>

namespace nebula::codegen::detail {

// Only the registered bridge functions promise read-only access. Their
// noescape annotation distinguishes new packages with both ABI overloads
// from older C++ adapters that export only the by-value signature.
inline bool uses_readonly_hash_bridge(const nir::Function& fn) {
  const auto& name = fn.qualified_name;
  if (name.package_name != "nebula-crypto" || name.module_name != "hash" ||
      name.local_name != fn.name || fn.params.size() != 1 || fn.params.front().is_ref ||
      std::find(fn.annotations.begin(), fn.annotations.end(), "param0_noescape") == fn.annotations.end()) {
    return false;
  }
  const auto& input = fn.params.front().ty;
  if (fn.name == "__nebula_crypto_from_hex") return input.kind == frontend::Ty::Kind::String;
  if (fn.name != "__nebula_crypto_hex" && fn.name != "__nebula_crypto_blake3" &&
      fn.name != "__nebula_crypto_sha3_256" && fn.name != "__nebula_crypto_sha3_512") {
    return false;
  }
  const auto& type = input.qualified_name;
  return input.kind == frontend::Ty::Kind::Struct && type && type->package_name == "std" &&
         type->module_name == "bytes" && type->local_name == "Bytes";
}

inline bool extern_uses_hosted_const_ref_contract(const nir::Function& fn) {
  if (!fn.is_extern || fn.is_async) return false;
  if (uses_readonly_hash_bridge(fn)) return true;
  // Only exact native-hosted preview surfaces that opt into the C++ const-ref ABI belong here.
  // Runtime std externs keep their by-value wrapper signatures unless their definitions move too.
  static const std::unordered_set<std::string_view> kConstRefExterns = {
      "__nebula_ui_headless_action_summary_wire",
      "__nebula_ui_headless_dispatch_action_wire",
      "__nebula_ui_headless_dispatch_action_summary_wire",
      "__nebula_ui_typed_snapshot_text",
      "__nebula_rt_json_get_string",
      "__nebula_rt_json_get_int",
      "__nebula_rt_json_get_bool",
      "__nebula_rt_json_get_value",
      "__nebula_rt_json_as_string",
      "__nebula_rt_json_as_int",
      "__nebula_rt_json_as_bool",
      "__nebula_rt_json_array_len",
      "__nebula_rt_json_array_get",
      "__nebula_thin_host_generated_command_kind",
      "__nebula_thin_host_generated_command_correlation_id",
      "__nebula_thin_host_generated_command_state_revision",
      "__nebula_thin_host_generated_command_payload",
      "__nebula_thin_host_generated_command_payload_string",
      "__nebula_thin_host_generated_command_payload_int",
      "__nebula_thin_host_generated_command_payload_bool",
  };
  return kConstRefExterns.contains(fn.name);
}

} // namespace nebula::codegen::detail
