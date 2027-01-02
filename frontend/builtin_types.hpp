#pragma once

#include "frontend/types.hpp"
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nebula::frontend {

inline QualifiedName std_name(std::string module_name, std::string local_name) {
  QualifiedName name;
  name.package_name = "std";
  name.module_name = std::move(module_name);
  name.local_name = std::move(local_name);
  return name;
}

inline bool matches_std_name(const std::optional<QualifiedName>& name,
                             std::string_view module_name,
                             std::string_view local_name) {
  return name.has_value() && name->package_name == "std" && name->module_name == module_name &&
         name->local_name == local_name;
}

inline Ty std_struct_ty(std::string module_name,
                        std::string local_name,
                        std::vector<Ty> type_args = {}) {
  const QualifiedName qualified = std_name(std::move(module_name), std::move(local_name));
  return Ty::Struct(qualified.local_name, std::move(type_args), qualified);
}

inline Ty std_enum_ty(std::string module_name,
                      std::string local_name,
                      std::vector<Ty> type_args = {}) {
  const QualifiedName qualified = std_name(std::move(module_name), std::move(local_name));
  return Ty::Enum(qualified.local_name, std::move(type_args), qualified);
}

inline Ty future_ty(Ty inner) { return std_struct_ty("task", "Future", {std::move(inner)}); }
inline Ty task_ty(Ty inner) { return std_struct_ty("task", "Task", {std::move(inner)}); }
inline Ty duration_ty() { return std_struct_ty("time", "Duration"); }
inline Ty json_ty() { return std_struct_ty("json", "Json"); }
inline Ty result_ty(Ty ok, Ty err) { return std_enum_ty("result", "Result", {std::move(ok), std::move(err)}); }

inline bool is_future_ty(const Ty& ty) {
  return ty.kind == Ty::Kind::Struct && matches_std_name(ty.qualified_name, "task", "Future") &&
         ty.type_args.size() == 1;
}

inline bool is_task_ty(const Ty& ty) {
  return ty.kind == Ty::Kind::Struct && matches_std_name(ty.qualified_name, "task", "Task") &&
         ty.type_args.size() == 1;
}

inline bool is_async_handle(const Ty& ty) {
  return is_future_ty(ty) || is_task_ty(ty);
}

inline bool is_duration_ty(const Ty& ty) {
  return ty.kind == Ty::Kind::Struct && matches_std_name(ty.qualified_name, "time", "Duration") &&
         ty.type_args.empty();
}

inline bool is_json_ty(const Ty& ty) {
  return ty.kind == Ty::Kind::Struct && matches_std_name(ty.qualified_name, "json", "Json") &&
         ty.type_args.empty();
}

inline bool is_ui_prop_ty(const Ty& ty) {
  return ty.kind == Ty::Kind::String || ty.kind == Ty::Kind::Int || ty.kind == Ty::Kind::Bool ||
         ty.kind == Ty::Kind::Unknown || is_json_ty(ty);
}

inline bool is_nebula_db_postgres_handle_struct_name(const QualifiedName& name) {
  if (name.package_name != "nebula-db-postgres") return false;
  if (name.module_name != "postgres") return false;
  return name.local_name == "Connection" || name.local_name == "Transaction" ||
         name.local_name == "ResultSet" || name.local_name == "Row";
}

inline bool is_pinned_name(const QualifiedName& name) {
  return name.package_name == "std" && name.module_name == "pin" && name.local_name == "Pinned";
}

inline bool is_vector_name(const QualifiedName& name) {
  return name.package_name == "std" && name.module_name == "vec" && name.local_name == "Vec";
}

inline bool is_joined_name(const QualifiedName& name) {
  return name.package_name == "std" && name.module_name == "task" && name.local_name == "Joined";
}

inline bool has_storage_requirements(const QualifiedName& name) {
  return is_pinned_name(name) || is_vector_name(name) || is_joined_name(name);
}

inline bool is_vector_query(const QualifiedName& name) {
  return name.package_name == "std" && name.module_name == "vec" &&
         (name.local_name == "len" || name.local_name == "is_empty" ||
          name.local_name == "get_or" || name.local_name == "at");
}

inline bool is_collection_operation(const QualifiedName& name) {
  if (is_vector_query(name)) return true;
  if (name.package_name == "std" && name.module_name == "vec")
    return name.local_name == "push" || name.local_name == "set_at" ||
           name.local_name == "pop" || name.local_name == "slice";
  return name.package_name == "std" && name.module_name == "pin" &&
         (name.local_name == "pin_at" || name.local_name == "pin_read" ||
          name.local_name == "pin_write" || name.local_name == "pin_select");
}

inline bool is_non_constructible_runtime_backed_struct(const QualifiedName& name) {
  if (name.package_name == "std") {
    if (is_pinned_name(name) || is_joined_name(name)) return true;
    if (name.module_name == "bytes" && name.local_name == "Bytes") return true;
    if (name.module_name == "json" && name.local_name == "Json") return true;
    if (name.module_name == "json" && name.local_name == "JsonArrayBuilder") return true;
    if (name.module_name == "http" &&
        (name.local_name == "RouteParams2" || name.local_name == "RouteParams3" ||
         name.local_name == "RoutePattern")) {
      return true;
    }
    if (name.module_name == "net" &&
        (name.local_name == "SocketAddr" || name.local_name == "TcpListener" ||
         name.local_name == "TcpStream")) {
      return true;
    }
  }
  if (name.package_name == "nebula-crypto") {
    if (name.module_name == "aead" && name.local_name == "ChaCha20Poly1305Key") {
      return true;
    }
    if (name.module_name == "pqc.kem" &&
        (name.local_name == "MlKem768KeyPair" || name.local_name == "MlKem768PublicKey" ||
         name.local_name == "MlKem768SecretKey" || name.local_name == "MlKem768Ciphertext" ||
         name.local_name == "MlKem768SharedSecret" ||
         name.local_name == "MlKem768Encapsulation")) {
      return true;
    }
    if (name.module_name == "pqc.sign" &&
        (name.local_name == "MlDsa65KeyPair" || name.local_name == "MlDsa65PublicKey" ||
         name.local_name == "MlDsa65SecretKey" || name.local_name == "MlDsa65Signature")) {
      return true;
    }
  }
  if (name.package_name == "nebula-tls") {
    if (name.module_name == "client" &&
        (name.local_name == "TlsTrustStore" || name.local_name == "TlsServerName" ||
         name.local_name == "TlsClientIdentity" || name.local_name == "TlsVersionPolicy" ||
         name.local_name == "TlsAlpnPolicy" || name.local_name == "ClientConfig" ||
         name.local_name == "TlsClientStream")) {
      return true;
    }
  }
  if (name.package_name == "nebula-tls-server") {
    if (name.module_name == "server" &&
        (name.local_name == "ServerIdentity" || name.local_name == "ServerConfig" ||
         name.local_name == "TlsListener" || name.local_name == "TlsServerStream")) {
      return true;
    }
  }
  if (name.package_name == "nebula-db-sqlite") {
    if (name.module_name == "sqlite" &&
        (name.local_name == "Connection" || name.local_name == "Transaction" ||
         name.local_name == "ResultSet" || name.local_name == "Row")) {
      return true;
    }
  }
  return false;
}

inline std::string runtime_backed_struct_kind_label(const QualifiedName& name) {
  if (name.package_name == "std") return "runtime-managed std type";
  if (name.package_name == "nebula-crypto") return "runtime-backed crypto type";
  if (name.package_name == "nebula-tls") return "runtime-backed tls type";
  if (name.package_name == "nebula-tls-server") return "runtime-backed tls server type";
  if (name.package_name == "nebula-db-sqlite") return "runtime-backed sqlite type";
  return "runtime-backed type";
}

inline std::optional<Ty> future_inner_ty(const Ty& ty) {
  if (!is_future_ty(ty)) return std::nullopt;
  return ty.type_args.front();
}

inline std::optional<Ty> task_inner_ty(const Ty& ty) {
  if (!is_task_ty(ty)) return std::nullopt;
  return ty.type_args.front();
}

} // namespace nebula::frontend
