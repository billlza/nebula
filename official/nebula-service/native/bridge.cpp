#include "runtime/nebula_runtime.hpp"

#include <exception>
#include <string>

namespace {

using HttpResponse = nebula::rt::HttpResponse;
using ResponseResult = nebula::rt::Result<HttpResponse, std::string>;
using CaughtResponse = nebula::rt::Result<HttpResponse, std::string>;
using CaughtResponseResult = nebula::rt::Result<ResponseResult, std::string>;

inline std::string describe_std_exception(const std::exception& ex) {
  return std::string(ex.what());
}

} // namespace

nebula::rt::Future<CaughtResponse> __nebula_service_catch_response_panic(
    nebula::rt::Future<HttpResponse> future) {
  try {
    co_return nebula::rt::ok_result<HttpResponse>(co_await std::move(future));
  } catch (const nebula::rt::UserPanic& ex) {
    co_return nebula::rt::err_result<HttpResponse>(ex.what());
  } catch (const std::bad_alloc&) {
    // Building an error response would depend on the exhausted allocator.
    throw;
  } catch (const std::exception& ex) {
    co_return nebula::rt::err_result<HttpResponse>(describe_std_exception(ex));
  } catch (...) {
    co_return nebula::rt::err_result<HttpResponse>("unknown handler exception");
  }
}

nebula::rt::Future<CaughtResponseResult> __nebula_service_catch_result_response_panic(
    nebula::rt::Future<ResponseResult> future) {
  try {
    co_return nebula::rt::ok_result<ResponseResult>(co_await std::move(future));
  } catch (const nebula::rt::UserPanic& ex) {
    co_return nebula::rt::err_result<ResponseResult>(ex.what());
  } catch (const std::bad_alloc&) {
    // Building an error response would depend on the exhausted allocator.
    throw;
  } catch (const std::exception& ex) {
    co_return nebula::rt::err_result<ResponseResult>(describe_std_exception(ex));
  } catch (...) {
    co_return nebula::rt::err_result<ResponseResult>("unknown handler exception");
  }
}

// The service reports progress only from its cooperative listener/request
// loop. A helper thread could keep a stalled dispatcher looking healthy.
#if defined(__linux__)
#include <charconv>
#include <sys/un.h>
#include <string_view>

namespace {
bool parse_positive(std::string_view text, std::int64_t& value) {
  if (text.empty()) return false;
  const char* end = text.data() + text.size();
  const auto result = std::from_chars(text.data(), end, value);
  return result.ec == std::errc{} && result.ptr == end && value > 0;
}

std::string read_control(const std::string& path) {
  std::ifstream file(path);
  std::string line;
  if (!std::getline(file, line)) return {};
  return line;
}

bool worker_limits_active() {
  const auto group = read_control("/proc/self/cgroup");
  if (!group.starts_with("0::/") || group.find("/../") != std::string::npos ||
      group.ends_with("/..")) return false;
  const auto dir = "/sys/fs/cgroup" + group.substr(3) + "/";
  std::int64_t high = 0, maximum = 0, tasks = 0;
  return parse_positive(read_control(dir + "memory.high"), high) &&
         parse_positive(read_control(dir + "memory.max"), maximum) && high < maximum &&
         read_control(dir + "memory.swap.max") == "0" &&
         read_control(dir + "memory.oom.group") == "1" &&
         parse_positive(read_control(dir + "pids.max"), tasks);
}

bool environment_is(const char* key, const char* expected) {
  const char* value = std::getenv(key);
  return value && std::strcmp(value, expected) == 0;
}

bool owned_by_process(const char* key) {
  const char* value = std::getenv(key);
  std::int64_t owner = 0;
  return value && parse_positive(value, owner) && owner == ::getpid();
}

constexpr int stored_fd = 3;

bool has_listen_metadata() {
  return std::getenv("LISTEN_PID") || std::getenv("LISTEN_FDS") ||
         std::getenv("LISTEN_FDNAMES") || std::getenv("LISTEN_PIDFDID");
}

bool matches_listener(int fd, const nebula::rt::SocketAddr& expected) {
  auto option_is = [fd](int option, int expected_value) {
    int value = 0;
    socklen_t size = sizeof(value);
    return ::getsockopt(fd, SOL_SOCKET, option, &value, &size) == 0 &&
           size == sizeof(value) && value == expected_value;
  };
  sockaddr_in actual{}, requested{};
  socklen_t size = sizeof(actual);
  if (expected.length != sizeof(requested) || expected.storage.ss_family != AF_INET ||
      ::getsockname(fd, reinterpret_cast<sockaddr*>(&actual), &size) < 0 ||
      size != sizeof(actual) || actual.sin_family != AF_INET)
    return false;
  std::memcpy(&requested, &expected.storage, sizeof(requested));
  const int flags = ::fcntl(fd, F_GETFL);
  return actual.sin_port == requested.sin_port &&
         actual.sin_addr.s_addr == requested.sin_addr.s_addr &&
         flags >= 0 && (flags & O_NONBLOCK) && option_is(SO_TYPE, SOCK_STREAM) &&
         option_is(SO_PROTOCOL, IPPROTO_TCP) && option_is(SO_ACCEPTCONN, 1);
}

nebula::rt::Result<nebula::rt::TcpListener, std::string>
restore_listener(const nebula::rt::SocketAddr& expected, const char* name) {
  using namespace nebula::rt;
  if (!owned_by_process("LISTEN_PID") || !environment_is("LISTEN_FDS", "1") ||
      !environment_is("LISTEN_FDNAMES", name))
    return err_result<TcpListener>("invalid systemd listener owner, count or name");
  // An inherited descriptor must still be open from exec. Mark it private
  // before adoption. A second call cannot acquire a second owner of fd 3.
  if (::fcntl(stored_fd, F_GETFD) != 0 || !matches_listener(stored_fd, expected))
    return err_result<TcpListener>("stored listener does not match the configured TCP endpoint");
  if (::fcntl(stored_fd, F_SETFD, FD_CLOEXEC) < 0)
    return err_result<TcpListener>("failed to make the stored listener private");
  SocketHandle guard(stored_fd);
  return ok_result(TcpListener{std::make_shared<SocketHandle>(std::move(guard))});
}

nebula::rt::Result<void, std::string> notify_manager(std::string_view message, int fd = -1) {
  using namespace nebula::rt;
  const char* endpoint = std::getenv("NOTIFY_SOCKET");
  sockaddr_un address{};
  if (!endpoint) return err_void_result("missing systemd notification endpoint");
  const std::string_view name(endpoint);
  if (name.size() < 2 || name.size() >= sizeof(address.sun_path) ||
      (name.front() != '/' && name.front() != '@'))
    return err_void_result("invalid systemd notification endpoint");

  address.sun_family = AF_UNIX;
  std::memcpy(address.sun_path, name.data(), name.size());
  const bool abstract = name.front() == '@';
  if (abstract) address.sun_path[0] = '\0';
  const auto size = static_cast<socklen_t>(offsetof(sockaddr_un, sun_path) +
                                          name.size() + (abstract ? 0 : 1));
  SocketHandle socket(::socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
  if (!socket.valid())
    return err_void_result("systemd notification socket failed: " + socket_error_message(errno));
  std::array<char, 128> payload{};
  if (message.size() > payload.size()) return err_void_result("systemd notification too long");
  std::memcpy(payload.data(), message.data(), message.size());
  iovec part{payload.data(), message.size()};
  msghdr packet{};
  packet.msg_name = &address;
  packet.msg_namelen = size;
  packet.msg_iov = &part;
  packet.msg_iovlen = 1;
  alignas(cmsghdr) unsigned char control[CMSG_SPACE(sizeof(int))]{};
  if (fd >= 0) {
    packet.msg_control = control;
    packet.msg_controllen = sizeof(control);
    auto* header = CMSG_FIRSTHDR(&packet);
    header->cmsg_level = SOL_SOCKET;
    header->cmsg_type = SCM_RIGHTS;
    header->cmsg_len = CMSG_LEN(sizeof(int));
    std::memcpy(CMSG_DATA(header), &fd, sizeof(fd));
  }
  const auto sent = ::sendmsg(socket.fd, &packet, MSG_NOSIGNAL);
  if (sent < 0)
    return err_void_result("systemd notification failed: " + socket_error_message(errno));
  if (static_cast<std::size_t>(sent) != message.size())
    return err_void_result("incomplete systemd notification");
  return ok_void_result();
}
} // namespace
#endif

namespace {
enum class Transport { Http, Tls };

template <Transport transport>
nebula::rt::Future<nebula::rt::Result<nebula::rt::TcpListener, std::string>>
bind_service_socket(nebula::rt::SocketAddr addr) {
  using namespace nebula::rt;
  const char* option = std::getenv("NEBULA_SYSTEMD_FDSTORE");
  if (!option || std::strcmp(option, "0") == 0) {
#if defined(__linux__)
    if (environment_is("NEBULA_SYSTEMD_WATCHDOG", "1") && has_listen_metadata())
      co_return err_result<TcpListener>("unexpected systemd listener without fdstore");
#endif
    co_return co_await bind_listener(addr);
  }
  if (std::strcmp(option, "1") != 0)
    co_return err_result<TcpListener>("NEBULA_SYSTEMD_FDSTORE expects 0 or 1");
#if defined(__linux__)
  if (!environment_is("NEBULA_SYSTEMD_WATCHDOG", "1") || !owned_by_process("WATCHDOG_PID") ||
      !environment_is("FDSTORE", "1"))
    co_return err_result<TcpListener>("fdstore requires the main watchdog process and one slot");
  auto port = socket_addr_port(addr);
  if (result_is_err(port) || result_ok_ref(port) == 0)
    co_return err_result<TcpListener>("fdstore requires a fixed TCP port");
  if (has_listen_metadata())
    co_return restore_listener(addr, transport == Transport::Tls ? "nebula-tls" : "nebula-http");
  co_return co_await bind_listener(addr, 128);
#else
  co_return err_result<TcpListener>("systemd listener recovery requires Linux");
#endif
}

template <Transport transport>
nebula::rt::Result<std::int64_t, std::string> start_watchdog(
    nebula::rt::TcpListener listener, std::int64_t poll_ms, std::int64_t read_ms,
    std::int64_t handler_ms, std::int64_t write_ms, std::int64_t idle_ms) {
  using namespace nebula::rt;
  const char* option = std::getenv("NEBULA_SYSTEMD_WATCHDOG");
  if (!option || std::strcmp(option, "0") == 0) return ok_result<std::int64_t>(0);
  if (std::strcmp(option, "1") != 0)
    return err_result<std::int64_t>("NEBULA_SYSTEMD_WATCHDOG expects 0 or 1");
  if (!listener.handle || !listener.handle->valid())
    return err_result<std::int64_t>("watchdog requires an active listener");
  if (poll_ms <= 0 || read_ms <= 0 || handler_ms <= 0 || write_ms <= 0 || idle_ms < 0)
    return err_result<std::int64_t>("watchdog requires bounded service and drain intervals");
#if defined(__linux__)
  const char* usec = std::getenv("WATCHDOG_USEC");
  std::int64_t window = 0;
  if (!owned_by_process("WATCHDOG_PID") || !usec || !parse_positive(usec, window))
    return err_result<std::int64_t>("invalid systemd watchdog owner or interval");

  // Reserve a full request and time for two progress checks. Subtract
  // from the budget so even malformed durations cannot wrap.
  const auto interval = window / 3000;
  auto remaining = interval;
  const auto handshake_ms = transport == Transport::Tls ? read_ms : 0;
  for (const auto cost : {poll_ms, handshake_ms, std::max(read_ms, idle_ms), handler_ms, write_ms}) {
    if (cost > remaining)
      return err_result<std::int64_t>("systemd watchdog window is too short for service deadlines");
    remaining -= cost;
  }
  if (!worker_limits_active())
    return err_result<std::int64_t>("watchdog requires active cgroup v2 memory and task limits");
  // Send only the listening socket, never a connection or request data.
  // systemd retains its copy across replacements and closes it on stop.
  const bool store = environment_is("NEBULA_SYSTEMD_FDSTORE", "1");
  if (store && (!environment_is("FDSTORE", "1") ||
                (has_listen_metadata() && listener.handle->fd != stored_fd)))
    return err_result<std::int64_t>("unexpected systemd listener or descriptor store");
  if (store && !has_listen_metadata()) {
    constexpr auto message = transport == Transport::Tls ? "FDSTORE=1\nFDNAME=nebula-tls"
                                                         : "FDSTORE=1\nFDNAME=nebula-http";
    auto sent = notify_manager(message, listener.handle->fd);
    if (result_is_err(sent)) return err_result<std::int64_t>(result_err_move(sent));
  }
  auto ready = notify_manager("READY=1\nWATCHDOG=1");
  if (result_is_err(ready)) return err_result<std::int64_t>(result_err_move(ready));
  return ok_result(interval);
#else
  return err_result<std::int64_t>("systemd service supervision requires Linux");
#endif
}

} // namespace

nebula::rt::Future<nebula::rt::Result<nebula::rt::TcpListener, std::string>>
__nebula_service_bind_listener(nebula::rt::SocketAddr addr) {
  return bind_service_socket<Transport::Http>(addr);
}

nebula::rt::Future<nebula::rt::Result<nebula::rt::TcpListener, std::string>>
__nebula_service_bind_tls_socket(nebula::rt::SocketAddr addr) {
  return bind_service_socket<Transport::Tls>(addr);
}

nebula::rt::Result<std::int64_t, std::string> __nebula_service_watchdog_start(
    nebula::rt::TcpListener listener, std::int64_t poll_ms, std::int64_t read_ms,
    std::int64_t handler_ms, std::int64_t write_ms, std::int64_t idle_ms) {
  return start_watchdog<Transport::Http>(std::move(listener), poll_ms, read_ms, handler_ms, write_ms, idle_ms);
}

nebula::rt::Result<std::int64_t, std::string> __nebula_service_tls_watchdog_start(
    nebula::rt::TlsServerListener listener, std::int64_t poll_ms, std::int64_t read_ms,
    std::int64_t handler_ms, std::int64_t write_ms, std::int64_t idle_ms) {
  if (!listener.state) return nebula::rt::err_result<std::int64_t>("uninitialized TLS listener");
  return start_watchdog<Transport::Tls>(std::move(listener.transport), poll_ms, read_ms, handler_ms,
                                        write_ms, idle_ms);
}

nebula::rt::Result<void, std::string> __nebula_service_watchdog_ping() {
#if defined(__linux__)
  // Recheck at the heartbeat cadence. A worker cannot keep advertising
  // healthy progress after the cgroup protections have disappeared.
  if (!owned_by_process("WATCHDOG_PID") || !worker_limits_active())
    return nebula::rt::err_void_result("watchdog owner or cgroup limits lost");
  return notify_manager("WATCHDOG=1");
#else
  return nebula::rt::err_void_result("systemd service supervision requires Linux");
#endif
}
