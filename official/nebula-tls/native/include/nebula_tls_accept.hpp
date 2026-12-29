#pragma once

#include "runtime/nebula_runtime.hpp"
#include <mbedtls/ssl.h>
#include <mbedtls/x509.h>

namespace nebula::tls {

// Only explicitly identified peer failures are local to one service
// connection. In particular, keep allocator, setup, RNG, wait and unknown
// errors visible to the caller. Never authorize a session on this path.
inline bool rejected_handshake(int code) {
  switch (code) {
  case MBEDTLS_ERR_SSL_NO_CLIENT_CERTIFICATE:
  case MBEDTLS_ERR_X509_CERT_VERIFY_FAILED:
  case MBEDTLS_ERR_SSL_BAD_CERTIFICATE:
  case MBEDTLS_ERR_SSL_INVALID_MAC:
  case MBEDTLS_ERR_SSL_INVALID_RECORD:
  case MBEDTLS_ERR_SSL_DECODE_ERROR:
  case MBEDTLS_ERR_SSL_UNEXPECTED_MESSAGE:
  case MBEDTLS_ERR_SSL_UNEXPECTED_RECORD:
  case MBEDTLS_ERR_SSL_FATAL_ALERT_MESSAGE:
  case MBEDTLS_ERR_SSL_BAD_PROTOCOL_VERSION:
  case MBEDTLS_ERR_SSL_UNSUPPORTED_EXTENSION:
  case MBEDTLS_ERR_SSL_NO_APPLICATION_PROTOCOL:
  case MBEDTLS_ERR_SSL_ILLEGAL_PARAMETER:
    return true;
  default:
    return false;
  }
}

enum class HandshakeKind { Established, Disconnected, Rejected, Expired, Fatal };

struct Handshake {
  HandshakeKind kind;
  rt::TlsServerStream stream;
  std::string message;

  static Handshake failed(std::string message) {
    return {HandshakeKind::Fatal, {}, std::move(message)};
  }

  static Handshake expired() {
    return {HandshakeKind::Expired, {}, "timeout"};
  }
};

using Session = rt::Result<rt::TlsServerStream, std::string>;
using Accept = rt::Result<Session, std::string>;

// The outer error belongs to the listener or the worker. Only a successful
// inner result can dispatch a request. Do not log certificate details here.
inline Accept service_outcome(Handshake outcome) {
  switch (outcome.kind) {
  case HandshakeKind::Fatal:
    return rt::err_result<Session>(std::move(outcome.message));
  case HandshakeKind::Established:
    return rt::ok_result(rt::ok_result(std::move(outcome.stream)));
  case HandshakeKind::Disconnected:
    return rt::ok_result(rt::err_result<rt::TlsServerStream>("peer disconnected"));
  case HandshakeKind::Rejected:
    return rt::ok_result(rt::err_result<rt::TlsServerStream>("handshake rejected"));
  case HandshakeKind::Expired:
    return rt::ok_result(rt::err_result<rt::TlsServerStream>("handshake timed out"));
  }
  throw std::logic_error("unknown TLS handshake outcome");
}

} // namespace nebula::tls
