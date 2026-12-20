#pragma once

#include "frontend/types.hpp"
#include <string_view>

namespace nebula::codegen {

inline bool matches_std_type(const frontend::Ty& t, std::string_view module_name, std::string_view local_name) {
  return t.qualified_name.has_value() && t.qualified_name->package_name == "std" &&
         t.qualified_name->module_name == module_name && t.qualified_name->local_name == local_name;
}

inline bool is_nebula_crypto_bytes_backed_struct_name(const nebula::frontend::QualifiedName& name) {
  if (name.package_name != "nebula-crypto") return false;
  if (name.module_name == "aead") {
    return name.local_name == "ChaCha20Poly1305Key";
  }
  if (name.module_name == "pqc.kem") {
    return name.local_name == "MlKem768KeyPair" || name.local_name == "MlKem768PublicKey" ||
           name.local_name == "MlKem768SecretKey" || name.local_name == "MlKem768Ciphertext" ||
           name.local_name == "MlKem768SharedSecret" || name.local_name == "MlKem768Encapsulation";
  }
  if (name.module_name == "pqc.sign") {
    return name.local_name == "MlDsa65KeyPair" || name.local_name == "MlDsa65PublicKey" ||
           name.local_name == "MlDsa65SecretKey" || name.local_name == "MlDsa65Signature";
  }
  return false;
}

inline bool matches_nebula_crypto_bytes_backed_type(const frontend::Ty& t) {
  return t.qualified_name.has_value() && is_nebula_crypto_bytes_backed_struct_name(*t.qualified_name);
}

inline bool is_nebula_tls_handle_struct_name(const nebula::frontend::QualifiedName& name) {
  if (name.package_name == "nebula-tls") {
    if (name.module_name != "client") return false;
    return name.local_name == "TlsTrustStore" || name.local_name == "TlsServerName" ||
           name.local_name == "TlsClientIdentity" || name.local_name == "TlsVersionPolicy" ||
           name.local_name == "TlsAlpnPolicy" || name.local_name == "ClientConfig" ||
           name.local_name == "TlsClientStream";
  }
  if (name.package_name == "nebula-tls-server") {
    if (name.module_name != "server") return false;
    return name.local_name == "ServerIdentity" || name.local_name == "ServerConfig" ||
           name.local_name == "TlsListener" || name.local_name == "TlsServerStream";
  }
  return false;
}

inline bool matches_nebula_tls_handle_type(const frontend::Ty& t) {
  return t.qualified_name.has_value() && is_nebula_tls_handle_struct_name(*t.qualified_name);
}

inline bool is_nebula_db_sqlite_handle_struct_name(const nebula::frontend::QualifiedName& name) {
  if (name.package_name != "nebula-db-sqlite") return false;
  if (name.module_name != "sqlite") return false;
  return name.local_name == "Connection" || name.local_name == "Transaction" ||
         name.local_name == "ResultSet" || name.local_name == "Row";
}

inline bool matches_nebula_db_sqlite_handle_type(const frontend::Ty& t) {
  return t.qualified_name.has_value() && is_nebula_db_sqlite_handle_struct_name(*t.qualified_name);
}

inline bool is_nebula_db_postgres_handle_struct_name(const nebula::frontend::QualifiedName& name) {
  if (name.package_name != "nebula-db-postgres") return false;
  if (name.module_name != "postgres") return false;
  return name.local_name == "Connection" || name.local_name == "Transaction" ||
         name.local_name == "ResultSet" || name.local_name == "Row";
}

inline bool matches_nebula_db_postgres_handle_type(const frontend::Ty& t) {
  return t.qualified_name.has_value() && is_nebula_db_postgres_handle_struct_name(*t.qualified_name);
}

} // namespace nebula::codegen
