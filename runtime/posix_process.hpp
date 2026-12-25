#pragma once

#if !defined(_WIN32)
#include "runtime/native_socket.hpp"
#include "runtime/posix_exit.hpp"

#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <cstdint>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

namespace nebula::rt::posix_process {

// Snapshot inherited strings in one buffer. The validated overrides are
// already owned by this invocation and must stay alive through spawn.
class SpawnEnvironment {
  std::vector<char> inherited_;
  std::vector<char*> entries_;

public:
  SpawnEnvironment(const SpawnEnvironment&) = delete;
  SpawnEnvironment& operator=(const SpawnEnvironment&) = delete;

  SpawnEnvironment(const char* const* base, std::vector<std::string>& overrides) {
    std::size_t count = 0;
    while (base && base[count]) ++count;
    entries_.reserve(count + overrides.size() + 1);
    if (count) {
      std::vector<std::string_view> names;
      names.reserve(overrides.size());
      for (std::string_view entry : overrides) names.push_back(entry.substr(0, entry.find('=')));
      std::ranges::sort(names);

      std::vector<std::string_view> retained;
      retained.reserve(count);
      std::size_t bytes = 0;
      for (; *base; ++base) {
        const std::string_view entry(*base);
        if (!names.empty() && std::ranges::binary_search(names, entry.substr(0, entry.find('='))))
          continue;
        if (entry.size() >= inherited_.max_size() - bytes)
          throw std::length_error("process environment too large");
        retained.push_back(entry);
        bytes += entry.size() + 1;
      }
      // Reserve the exact byte count, including each terminating NUL, so
      // later insertions cannot invalidate earlier pointers.
      inherited_.reserve(bytes);
      for (auto entry : retained) {
        const auto start = inherited_.size();
        inherited_.insert(inherited_.end(), entry.data(), entry.data() + entry.size() + 1);
        entries_.push_back(inherited_.data() + start);
      }
    }
    for (auto& entry : overrides) entries_.push_back(entry.data());
    entries_.push_back(nullptr);
  }

  char* const* data() const noexcept { return entries_.data(); }
};

struct Endpoint {
  int fd = -1;
  Endpoint() = default;
  Endpoint(const Endpoint&) = delete;
  Endpoint& operator=(const Endpoint&) = delete;
  ~Endpoint() { close(); }

  int close() noexcept {
    if (fd < 0 || ::close(std::exchange(fd, -1)) == 0) return 0;
    return errno;
  }

  // Even a caller with a closed standard stream must not have one
  // redirection overwrite the source of the next one.
  int make_private() {
    if (fd <= STDERR_FILENO) {
      const int copy = ::fcntl(fd, F_DUPFD_CLOEXEC, STDERR_FILENO + 1);
      if (copy < 0) return errno;
      const int error = close();
      fd = copy;
      return error;
    }
#if !defined(__linux__)
    if (::fcntl(fd, F_SETFD, FD_CLOEXEC) < 0) return errno;
#endif
    return 0;
  }
};

enum class Stream { Input, EmptyInput, Capture };

struct Channel {
  Endpoint parent;
  Endpoint child;

  int open(Stream stream) {
    const bool input = stream == Stream::Input;
    int pair[2];
    // A private socket for stdin allows per-send SIGPIPE protection.
    // Changing the process signal disposition would affect sibling tasks.
#if defined(__linux__)
    const int rc = input ? ::socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, pair)
                         : ::pipe2(pair, O_CLOEXEC);
#else
    const int rc = input ? ::socketpair(AF_UNIX, SOCK_STREAM, 0, pair) : ::pipe(pair);
#endif
    if (rc != 0) return errno;
    if (stream == Stream::EmptyInput) {
      // Give the child a blocking, read-only EOF before spawning it.
      // No sender, writable socket or path lookup is needed.
      child.fd = pair[0];
      parent.fd = pair[1];
      if (int error = parent.close()) return error;
      return child.make_private();
    }
    parent.fd = pair[0];
    child.fd = pair[1];
    if (int error = parent.make_private()) return error;
    if (int error = child.make_private()) return error;
    const int flags = ::fcntl(parent.fd, F_GETFL);
    if (flags < 0 || ::fcntl(parent.fd, F_SETFL, flags | O_NONBLOCK) < 0) return errno;
#if defined(__APPLE__)
    const int enabled = 1;
    if (input && ::setsockopt(parent.fd, SOL_SOCKET, SO_NOSIGPIPE, &enabled, sizeof(enabled)) < 0)
      return errno;
#endif
    return 0;
  }
};

// One bounded write per turn. Small commands keep the kernel default,
// and a larger existing socket buffer is never reduced.
struct InputWindow {
  int bytes = 64 * 1024;

  int prepare(int fd, std::size_t pending) {
    if (pending < static_cast<std::size_t>(bytes)) return 0;
    int current = 0;
    socklen_t size = sizeof(current);
    if (::getsockopt(fd, SOL_SOCKET, SO_SNDBUF, &current, &size) != 0) return errno;
    if (size != sizeof(current) || current <= 0) return EIO;
    if (current >= bytes || ::setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &bytes, sizeof(bytes)) == 0)
      return 0;
    // A larger queue is optional under memory pressure. Limit writes to
    // the verified existing capacity without a second allocation attempt.
    if (errno != ENOBUFS && errno != ENOMEM) return errno;
    bytes = current;
    return 0;
  }
};

struct Capture {
  Endpoint& stream;
  std::string& text;
  std::size_t cap;

  int receive() {
    char bytes[8192];
    // Bound even a continuously writable producer to one turn so that
    // stderr, input and the monotonic deadline all make progress.
    for (int i = 0; i < 8; ++i) {
      const auto count = ::read(stream.fd, bytes, sizeof(bytes));
      if (count == 0) return stream.close();
      if (count < 0) {
        if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) return 0;
        return errno;
      }
      if (text.size() < cap)
        text.append(bytes, std::min(cap - text.size(), static_cast<std::size_t>(count)));
    }
    return 0;
  }
};

class Child {
  using Clock = std::chrono::steady_clock;
  pid_t pid_ = -1;
  Channel input_, output_, error_;
  InputWindow window_;

  int configure(posix_spawn_file_actions_t& actions, posix_spawnattr_t& attributes,
                const std::string& cwd) {
    if (!cwd.empty()) {
#if defined(__APPLE__) && __ENVIRONMENT_MAC_OS_X_VERSION_MIN_REQUIRED__ >= 260000
      if (int rc = ::posix_spawn_file_actions_addchdir(&actions, cwd.c_str())) return rc;
#elif defined(__APPLE__) || (defined(__GLIBC__) && __GLIBC__ == 2 && __GLIBC_MINOR__ >= 34)
      if (int rc = ::posix_spawn_file_actions_addchdir_np(&actions, cwd.c_str())) return rc;
#else
      return ENOTSUP;
#endif
    }
    const int sources[] = {input_.child.fd, output_.child.fd, error_.child.fd};
    for (int i = 0; i < 3; ++i) {
      if (int rc = ::posix_spawn_file_actions_adddup2(&actions, sources[i], i)) return rc;
    }
    // Keep the caller's process group. A nested run must remain subject
    // to the outer CLI timeout and to the service manager's group cleanup.
#if defined(__APPLE__)
    return ::posix_spawnattr_setflags(&attributes, POSIX_SPAWN_CLOEXEC_DEFAULT);
#else
    (void)attributes;
#if defined(__GLIBC__) && __GLIBC__ == 2 && __GLIBC_MINOR__ >= 34
    return ::posix_spawn_file_actions_addclosefrom_np(&actions, 3);
#else
    return ENOTSUP;
#endif
#endif
  }

  int observe(int& status) noexcept {
    const auto rc = ::waitpid(pid_, &status, WNOHANG);
    if (rc < 0) {
      const int error = errno;
      if (error == ECHILD) pid_ = -1;
      return error;
    }
    if (rc == pid_) pid_ = -1;
    return 0;
  }

  int send_input(std::string_view& pending) {
    const auto count = ::send(input_.parent.fd, pending.data(),
                              std::min<std::size_t>(pending.size(), window_.bytes), socket_send_flags());
    if (count < 0) {
      if (errno == EPIPE || errno == ECONNRESET) return input_.parent.close();
      if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) return 0;
      return errno;
    }
    if (count == 0) return EIO;
    pending.remove_prefix(static_cast<std::size_t>(count));
    return pending.empty() ? input_.parent.close() : 0;
  }

public:
  Child() = default;
  Child(const Child&) = delete;
  Child& operator=(const Child&) = delete;
  ~Child() { (void)stop(); }

  // No allocation after spawn is needed to terminate or reap the direct
  // child, even when appending captured output throws.
  int stop() noexcept {
    if (pid_ < 0) return 0;
    int status = 0;
    const auto end = Clock::now() + std::chrono::seconds(2);
    bool sent = false;
    do {
      const int rc = observe(status);
      if (rc == EINTR) continue;
      if (rc || pid_ < 0) return rc;
      if (!sent) {
        if (::kill(pid_, SIGKILL) != 0 && errno != ESRCH) return errno;
        sent = true;
      }
      ::poll(nullptr, 0, 1);
    } while (Clock::now() < end);
    return ETIMEDOUT;
  }

  int start(const std::string& program, bool search, const std::string& cwd,
            char* const* args, char* const* env, std::optional<std::size_t> input_size = std::nullopt) {
    // Automatic reaping would remove the only stable child identity.
    struct sigaction disposition{};
    if (::sigaction(SIGCHLD, nullptr, &disposition) != 0) return errno;
    if (disposition.sa_handler == SIG_IGN || (disposition.sa_flags & SA_NOCLDWAIT)) return ECHILD;
    // An unspecified length still needs a sender for collect().
    if (int rc = input_.open(input_size == 0 ? Stream::EmptyInput : Stream::Input)) return rc;
    if (int rc = window_.prepare(input_.parent.fd, input_size.value_or(0))) return rc;
    if (int rc = output_.open(Stream::Capture)) return rc;
    if (int rc = error_.open(Stream::Capture)) return rc;
    posix_spawn_file_actions_t actions{};
    posix_spawnattr_t attributes{};
    if (int rc = ::posix_spawn_file_actions_init(&actions)) return rc;
    int rc = ::posix_spawnattr_init(&attributes);
    if (rc == 0) {
      rc = configure(actions, attributes, cwd);
      if (rc == 0) {
        pid_t child = -1;
        rc = search ? ::posix_spawnp(&child, program.c_str(), &actions, &attributes, args, env)
                    : ::posix_spawn(&child, program.c_str(), &actions, &attributes, args, env);
        if (rc == 0) pid_ = child;
      }
      const int released = ::posix_spawnattr_destroy(&attributes);
      if (rc == 0) rc = released;
    }
    const int released = ::posix_spawn_file_actions_destroy(&actions);
    if (rc) return rc;
    if (released) return released;
    if (int error = input_.child.close()) return error;
    if (int error = output_.child.close()) return error;
    return error_.child.close();
  }

  int collect(std::string_view input, std::int64_t timeout_ms, int& status, bool& timed_out,
              std::string& out, std::size_t out_cap, std::string& err, std::size_t err_cap) {
    using namespace std::chrono;
    const auto start = Clock::now();
    Capture output{output_.parent, out, out_cap};
    Capture errors{error_.parent, err, err_cap};
    if (input.empty()) {
      if (int rc = input_.parent.close()) return rc;
    } else if (input_.parent.fd < 0) {
      return EINVAL;
    }
    Clock::time_point cleanup_end{};
    constexpr std::array<timespec, 2> exit_delays{{{0, 1'000}, {0, 50'000}}};
    std::size_t next_delay = 0;
    posix::ExitWatch exit_watch;
    for (;;) {
      if (pid_ > 0) {
        const int rc = observe(status);
        if (rc && rc != EINTR) return rc;
      }
      if (pid_ < 0 && output.stream.fd < 0 && errors.stream.fd < 0) return 0;
      const auto now = Clock::now();
      // Compare elapsed time instead of adding an arbitrary Int to the clock.
      const auto left = timeout_ms - duration_cast<milliseconds>(now - start).count();
      if (left <= 0 && !timed_out) {
        if (pid_ < 0) return ETIMEDOUT; // A descendant kept a capture open.
        timed_out = true;
        if (::kill(pid_, SIGKILL) != 0 && errno != ESRCH) return errno;
        // A descendant can still hold the read end. Never feed it during cleanup.
        if (int rc = input_.parent.close()) return rc;
        cleanup_end = now + seconds(2);
      }
      if (timed_out && now >= cleanup_end) return ETIMEDOUT;
      std::array<pollfd, 3> fds{{{input_.parent.fd, POLLOUT, 0},
                                 {output.stream.fd, POLLIN, 0},
                                 {errors.stream.fd, POLLIN, 0}}};
      const auto budget = timed_out ? ceil<milliseconds>(cleanup_end - now).count() : left;
      const int wait_ms = static_cast<int>(std::min<std::int64_t>(budget, 50));
      if (fds[0].fd < 0 && fds[1].fd < 0 && fds[2].fd < 0) {
        // Most children become waitable just after EOF. Only register an
        // exit event for the longer tail, then recheck before sleeping.
        if (next_delay < exit_delays.size()) {
          const auto& delay = exit_delays[next_delay++];
          if (::nanosleep(&delay, nullptr) != 0 && errno != EINTR) return errno;
        } else if (!exit_watch.attempted()) {
          if (int rc = exit_watch.arm(pid_)) return rc;
        } else if (int rc = exit_watch.wait(-1, -1, exit_watch.fd() < 0 ? 1 : wait_ms)) {
          return rc;
        }
        continue;
      }
      if (::poll(fds.data(), fds.size(), fds[1].fd < 0 && fds[2].fd < 0 ? 1 : wait_ms) < 0) {
        if (errno == EINTR) continue;
        return errno;
      }
      if (fds[0].revents && duration_cast<milliseconds>(Clock::now() - start).count() < timeout_ms) {
        if (int rc = send_input(input)) return rc;
      }
      if (fds[1].revents) {
        if (int rc = output.receive()) return rc;
      }
      if (fds[2].revents) {
        if (int rc = errors.receive()) return rc;
      }
    }
  }
};

} // namespace nebula::rt::posix_process
#endif
