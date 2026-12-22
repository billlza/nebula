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

nebula::rt::Result<void, std::string> notify_manager(std::string_view message) {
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
  const auto sent = ::sendto(socket.fd, message.data(), message.size(), MSG_NOSIGNAL,
                             reinterpret_cast<const sockaddr*>(&address), size);
  if (sent < 0)
    return err_void_result("systemd notification failed: " + socket_error_message(errno));
  if (static_cast<std::size_t>(sent) != message.size())
    return err_void_result("incomplete systemd notification");
  return ok_void_result();
}
} // namespace
#endif

nebula::rt::Result<std::int64_t, std::string> __nebula_service_watchdog_start(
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
  const char* owner = std::getenv("WATCHDOG_PID");
  const char* usec = std::getenv("WATCHDOG_USEC");
  std::int64_t pid = 0, window = 0;
  if (!owner || !parse_positive(owner, pid) || pid != ::getpid() ||
      !usec || !parse_positive(usec, window))
    return err_result<std::int64_t>("invalid systemd watchdog owner or interval");

  // Reserve a full request and time for two progress checks. Subtract
  // from the budget so even malformed durations cannot wrap.
  const auto interval = window / 3000;
  auto remaining = interval;
  for (const auto cost : {poll_ms, std::max(read_ms, idle_ms), handler_ms, write_ms}) {
    if (cost > remaining)
      return err_result<std::int64_t>("systemd watchdog window is too short for service deadlines");
    remaining -= cost;
  }
  if (!worker_limits_active())
    return err_result<std::int64_t>("watchdog requires active cgroup v2 memory and task limits");
  auto ready = notify_manager("READY=1\nWATCHDOG=1");
  if (result_is_err(ready)) return err_result<std::int64_t>(result_err_move(ready));
  return ok_result(interval);
#else
  return err_result<std::int64_t>("systemd service supervision requires Linux");
#endif
}

nebula::rt::Result<void, std::string> __nebula_service_watchdog_ping() {
#if defined(__linux__)
  return notify_manager("WATCHDOG=1");
#else
  return nebula::rt::err_void_result("systemd service supervision requires Linux");
#endif
}
