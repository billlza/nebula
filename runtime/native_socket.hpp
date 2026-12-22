#pragma once

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <windows.h>
#include <ws2tcpip.h>
#else
#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

#include <algorithm>
#include <cerrno>
#include <cstddef>
#include <cstdint>
#include <string>
#include <system_error>
#include <utility>

namespace nebula::rt {

#if defined(_WIN32)
using NativeSocket = SOCKET;
using SocketLength = int;
inline constexpr NativeSocket kInvalidNativeSocket = INVALID_SOCKET;
#else
using NativeSocket = int;
using SocketLength = socklen_t;
inline constexpr NativeSocket kInvalidNativeSocket = -1;
#endif

// Only network operations initialize Winsock. A failed initialization
// returns to that operation and does not poison a subsequent attempt.
[[nodiscard]] inline int ensure_socket_runtime_initialized() {
#if defined(_WIN32)
  struct StartupError { int code; };
  try {
    static const bool initialized = [] {
      WSADATA data{};
      const int rc = WSAStartup(MAKEWORD(2, 2), &data);
      if (rc != 0) throw StartupError{rc};
      return true;
    }();
    (void)initialized;
  } catch (const StartupError& error) {
    return error.code;
  }
#endif
  return 0;
}

struct WakeSocketPair {
  NativeSocket reader = kInvalidNativeSocket;
  NativeSocket writer = kInvalidNativeSocket;
};

// A read may return a short chunk. A caller's upper bound is not a
// reservation, especially while multiple readers are suspended.
inline std::size_t stream_read_capacity(std::int64_t max_bytes) {
  constexpr std::int64_t chunk = 64 * 1024;
  return static_cast<std::size_t>(std::clamp<std::int64_t>(max_bytes, 0, chunk));
}

inline bool native_socket_valid(NativeSocket fd) {
#if defined(_WIN32)
  return fd != INVALID_SOCKET;
#else
  return fd >= 0;
#endif
}

inline int close_native_socket(NativeSocket fd) {
  if (!native_socket_valid(fd)) return 0;
#if defined(_WIN32)
  return closesocket(fd) == 0 ? 0 : WSAGetLastError();
#else
  return close(fd) == 0 ? 0 : errno;
#endif
}

inline int last_socket_error_code() {
#if defined(_WIN32)
  return WSAGetLastError();
#else
  return errno;
#endif
}

inline bool socket_error_is_would_block(int err) {
#if defined(_WIN32)
  return err == WSAEWOULDBLOCK || err == WSAEINPROGRESS || err == WSAEALREADY;
#else
  return err == EAGAIN || err == EWOULDBLOCK || err == EINPROGRESS || err == EALREADY;
#endif
}

inline bool socket_error_is_interrupted(int err) {
#if defined(_WIN32)
  return err == WSAEINTR;
#else
  return err == EINTR;
#endif
}

inline std::string socket_error_message(int err) {
#if defined(_WIN32)
  return "winsock error " + std::to_string(err);
#else
  return std::system_category().message(err);
#endif
}

inline bool set_socket_nonblocking(NativeSocket fd) {
#if defined(_WIN32)
  u_long mode = 1;
  return ioctlsocket(fd, FIONBIO, &mode) == 0;
#else
  const int flags = fcntl(fd, F_GETFL, 0);
  if (flags < 0) return false;
  if (fcntl(fd, F_SETFL, flags | O_NONBLOCK) != 0) return false;
#if defined(__APPLE__)
  int no_sigpipe = 1;
  if (setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &no_sigpipe, sizeof(no_sigpipe)) != 0) return false;
#endif
  return true;
#endif
}

inline int socket_send_flags() {
#if defined(MSG_NOSIGNAL)
  return MSG_NOSIGNAL;
#else
  return 0;
#endif
}

struct SocketAddr {
  sockaddr_storage storage{};
  SocketLength length = 0;
};

struct SocketHandle {
  NativeSocket fd = kInvalidNativeSocket;
  bool rejected_http_frame = false;

  SocketHandle() = default;
  explicit SocketHandle(NativeSocket native_fd) : fd(native_fd) {}

  SocketHandle(const SocketHandle&) = delete;
  SocketHandle& operator=(const SocketHandle&) = delete;

  SocketHandle(SocketHandle&& other) noexcept
      : fd(std::exchange(other.fd, kInvalidNativeSocket)),
        rejected_http_frame(std::exchange(other.rejected_http_frame, false)) {}

  SocketHandle& operator=(SocketHandle&& other) noexcept {
    if (this == &other) return *this;
    close_native_socket(fd);
    fd = std::exchange(other.fd, kInvalidNativeSocket);
    rejected_http_frame = std::exchange(other.rejected_http_frame, false);
    return *this;
  }

  ~SocketHandle() {
    close_native_socket(fd);
  }

  bool valid() const { return native_socket_valid(fd); }
};

// Only used at final close after an HTTP framing error. Closing a TCP
// socket with unread input can reset the connection before the peer sees
// the error response. Stop sending and discard only queued data. Runtime
// streams are nonblocking, and the syscall budget also bounds interruptions.
inline int finish_rejected_http_stream(NativeSocket fd) {
#if defined(_WIN32)
  constexpr int send_side = SD_SEND;
#else
  constexpr int send_side = SHUT_WR;
#endif
  if (::shutdown(fd, send_side) != 0) return last_socket_error_code();
  char buffer[4096];
  constexpr int max_reads = 16;
  for (int attempt = 0; attempt < max_reads; ++attempt) {
    const auto count = ::recv(fd, buffer, sizeof(buffer), 0);
    if (count > 0) continue;
    if (count == 0) return 0;
    const int error = last_socket_error_code();
    if (socket_error_is_interrupted(error) && attempt + 1 < max_reads) continue;
    return socket_error_is_would_block(error) ? 0 : error;
  }
  return 0;
}

} // namespace nebula::rt
