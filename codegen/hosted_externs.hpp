#pragma once

#include "codegen/constant_returns.hpp"
#include "frontend/external_contract.hpp"
#include "nir/ir.hpp"
#include "nir/runtime_ops.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <optional>
#include <span>
#include <string_view>
#include <unordered_set>

namespace nebula::codegen::detail {

inline constexpr std::string_view string_length_name = "__nebula_rt_string_len";

// Keep the owning wrapper for callbacks and previously emitted programs.
// Only a direct call to the exact synchronous runtime declaration can borrow.
inline bool is_string_length_extern(const nir::Function& fn) {
  using Kind = frontend::Ty::Kind;
  return fn.is_extern && !fn.is_async && !fn.body && fn.type_params.empty() &&
         fn.name == string_length_name && fn.qualified_name.local_name == fn.name &&
         fn.params.size() == 1 && !fn.params.front().is_ref &&
         fn.params.front().ty.kind == Kind::String && fn.ret.kind == Kind::Int;
}

inline std::optional<nir::RuntimeStdCall> hosted_runtime_call(const FunctionSymbolMap& symbols,
                                                            const nir::Expr::Call& call) {
  if (call.kind == nir::CallKind::Direct && call.resolved_callee &&
      call.resolved_callee->local_name == string_length_name && call.args.size() == 1 &&
      call.args.front()->ty.kind == frontend::Ty::Kind::String &&
      (call.args_ref.empty() || (call.args_ref.size() == 1 && !call.args_ref.front()))) {
    const auto it = symbols.find(nir::call_target_identity(call));
    if (it != symbols.end() && it->second.is_string_length)
      return nir::RuntimeStdCall{"nebula::rt::string_byte_count", true};
  }
  return nir::runtime_std_call(call);
}

// A noescape annotation alone says nothing about which C++ ABI a package
// exports. Require the exact registered declaration and a read-only contract
// on every aggregate input. Earlier packages retain their by-value calls.
inline bool uses_readonly_package_bridge(const nir::Function& fn) {
  using Kind = frontend::Ty::Kind;
  const auto& name = fn.qualified_name;
  const bool message = name.package_name == "nebula-thin-host-bridge";
  if ((!message && name.package_name != "nebula-crypto") || name.local_name != fn.name ||
      !fn.type_params.empty() || fn.params.empty() || fn.annotations.empty() ||
      (message && fn.ret.kind != Kind::String)) {
    return false;
  }

  struct Signature {
    std::string_view module;
    std::string_view symbol;
    std::array<std::string_view, 5> inputs;
  };
  static constexpr Signature crypto[] = {
      {"hash", "__nebula_crypto_blake3", {"Bytes"}},
      {"hash", "__nebula_crypto_sha3_256", {"Bytes"}},
      {"hash", "__nebula_crypto_sha3_512", {"Bytes"}},
      {"hash", "__nebula_crypto_hex", {"Bytes"}},
      {"hash", "__nebula_crypto_from_hex", {"String"}},
      {"kdf", "__nebula_crypto_blake3_derive_key", {"String", "Bytes", "Int"}},
      {"mac", "__nebula_crypto_hmac_sha256_hex", {"String", "Bytes"}},
      {"mac", "__nebula_crypto_constant_time_equal_text", {"String", "String"}},
      {"aead", "__nebula_crypto_chacha20_poly1305_seal", {"ChaCha20Poly1305Key", "Bytes", "Bytes", "Bytes"}},
      {"aead", "__nebula_crypto_chacha20_poly1305_open", {"ChaCha20Poly1305Key", "Bytes", "Bytes", "Bytes"}},
      {"pqc.kem", "__nebula_crypto_ml_kem_768_keypair_public_key", {"MlKem768KeyPair"}},
      {"pqc.kem", "__nebula_crypto_ml_kem_768_keypair_secret_key", {"MlKem768KeyPair"}},
      {"pqc.kem", "__nebula_crypto_ml_kem_768_encapsulate", {"MlKem768PublicKey"}},
      {"pqc.kem", "__nebula_crypto_ml_kem_768_encapsulation_ciphertext", {"MlKem768Encapsulation"}},
      {"pqc.kem", "__nebula_crypto_ml_kem_768_encapsulation_shared_secret", {"MlKem768Encapsulation"}},
      {"pqc.kem", "__nebula_crypto_ml_kem_768_decapsulate", {"MlKem768SecretKey", "MlKem768Ciphertext"}},
      {"pqc.sign", "__nebula_crypto_ml_dsa_65_keypair_public_key", {"MlDsa65KeyPair"}},
      {"pqc.sign", "__nebula_crypto_ml_dsa_65_keypair_secret_key", {"MlDsa65KeyPair"}},
      {"pqc.sign", "__nebula_crypto_ml_dsa_65_sign", {"MlDsa65SecretKey", "Bytes"}},
      {"pqc.sign", "__nebula_crypto_ml_dsa_65_verify", {"MlDsa65PublicKey", "Bytes", "MlDsa65Signature"}},
  };
  static constexpr Signature encoders[] = {
      {"host_bridge", "__nebula_thin_host_encode_command_text", {"String", "String", "Int"}},
      {"host_bridge", "__nebula_thin_host_encode_command_payload_text", {"String", "String", "String", "Int"}},
      {"host_bridge", "__nebula_thin_host_encode_event_text", {"String", "Json", "Bool", "String", "Int"}},
      {"host_bridge", "__nebula_thin_host_encode_event_payload_text", {"String", "String", "Bool", "String", "Int"}},
      {"host_bridge", "__nebula_thin_host_encode_snapshot_text", {"String", "Json", "Int"}},
      {"host_bridge", "__nebula_thin_host_encode_snapshot_payload_text", {"String", "String", "Int"}},
  };
  using Signatures = std::span<const Signature>;
  const auto signatures = message ? Signatures{encoders} : Signatures{crypto};
  const auto signature = std::ranges::find_if(signatures, [&](const Signature& item) {
    return name.module_name == item.module && fn.name == item.symbol;
  });
  if (signature == signatures.end()) return false;
  const auto& inputs = signature->inputs;
  if (fn.params.size() > inputs.size() ||
      (fn.params.size() < inputs.size() && !inputs[fn.params.size()].empty())) {
    return false;
  }

  const auto contract = frontend::parse_external_escape_contract(fn.annotations, fn.params.size());
  if (!contract.errors.empty() || (message && !contract.returns_fresh)) return false;
  for (std::size_t i = 0; i < fn.params.size(); ++i) {
    const auto& param = fn.params[i];
    const auto expected = inputs[i];
    if (param.is_ref || expected.empty() || !param.ty.type_args.empty()) return false;
    if (expected == "Int" || expected == "Bool") {
      if (param.ty.kind != (expected == "Int" ? Kind::Int : Kind::Bool)) return false;
      continue;
    }
    if (contract.param_states[i] != frontend::ExternalEscapeState::NoEscape ||
        contract.return_depends_on_param[i]) return false;
    if (expected == "String") {
      if (param.ty.kind != Kind::String) return false;
      continue;
    }
    const auto& type = param.ty.qualified_name;
    if (param.ty.kind != Kind::Struct || !type || type->local_name != expected) return false;
    if (expected == "Bytes" || expected == "Json") {
      const auto module = expected == "Bytes" ? "bytes" : "json";
      if (type->package_name != "std" || type->module_name != module) return false;
    } else if (type->package_name != name.package_name || type->module_name != name.module_name) {
      return false;
    }
  }
  return true;
}

inline bool extern_uses_hosted_const_ref_contract(const nir::Function& fn) {
  if (!fn.is_extern || fn.is_async) return false;
  if (uses_readonly_package_bridge(fn)) return true;
  // Only exact native-hosted preview surfaces that opt into the C++ const-ref ABI belong here.
  // Runtime std externs keep their by-value wrapper signatures unless their definitions move too.
  static const std::unordered_set<std::string_view> kConstRefExterns = {
      "__nebula_ui_headless_patch_kind_wire",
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
