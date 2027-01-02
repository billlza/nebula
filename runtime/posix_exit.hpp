#pragma once

#if !defined(_WIN32)
#include <array>
#include <cerrno>
#include <cstdint>
#include <utility>

#include <fcntl.h>
#include <poll.h>
#include <unistd.h>
#if defined(__APPLE__)
#include <sys/event.h>
#elif defined(__linux__)
#include <sys/syscall.h>
#endif

namespace nebula::posix {

// A one-shot wakeup only. The owner must still observe its child after
// arming and after every wait, and retains sole responsibility for reaping.
class ExitWatch {
  int fd_ = -1;
  bool attempted_ = false;
  unsigned char early_rechecks_ = 0;

  int retire() noexcept {
    if (fd_ < 0 || ::close(std::exchange(fd_, -1)) == 0) return 0;
    return errno;
  }

  int unavailable(int error) noexcept {
    if (int rc = retire()) return rc;
    // Registration can race exit or run out of descriptors. Keep the
    // caller's bounded timer in these cases, without retrying allocation.
    if (error == ESRCH) {
      early_rechecks_ = 2;
      return 0;
    }
    if (error == ENOSYS || error == EINTR || error == EMFILE ||
        error == ENFILE || error == ENOMEM || error == ENOBUFS || error == EAGAIN)
      return 0;
    return error;
  }

public:
  ExitWatch() = default;
  ExitWatch(const ExitWatch&) = delete;
  ExitWatch& operator=(const ExitWatch&) = delete;
  ~ExitWatch() { retire(); }

  bool attempted() const noexcept { return attempted_; }
  int fd() const noexcept { return fd_; }

  // A one-shot wakeup can precede a waitable status. Bound the next two
  // sleeps in that narrow race, without shortening ordinary timer fallback
  // under descriptor pressure or turning a long-running child into a spin.
  int next_wait_ms(int requested) const noexcept {
    return early_rechecks_ && requested > 1 ? 1 : requested;
  }

  int arm(pid_t pid) noexcept {
    if (attempted_ || pid <= 0) return EINVAL;
    attempted_ = true;
#if defined(__APPLE__)
    fd_ = ::kqueue();
#elif defined(__linux__) && defined(SYS_pidfd_open)
    fd_ = static_cast<int>(::syscall(SYS_pidfd_open, pid, 0U));
#else
    return 0;
#endif
    if (fd_ < 0) return unavailable(errno);
    // Never occupy a closed standard stream while waiting.
    if (fd_ <= STDERR_FILENO) return retire();
#if defined(__APPLE__)
    if (::fcntl(fd_, F_SETFD, FD_CLOEXEC) < 0) return unavailable(errno);
    struct kevent change{};
    EV_SET(&change, static_cast<std::uintptr_t>(pid), EVFILT_PROC, EV_ADD | EV_ONESHOT,
           NOTE_EXIT, 0, nullptr);
    if (::kevent(fd_, &change, 1, nullptr, 0, nullptr) < 0) return unavailable(errno);
#endif
    return 0;
  }

  int wait(int output, int errors, int timeout_ms) noexcept {
    std::array<pollfd, 3> fds{{{output, POLLIN, 0}, {errors, POLLIN, 0}, {fd_, POLLIN, 0}}};
    const int timeout = next_wait_ms(timeout_ms);
    if (early_rechecks_ && timeout > 0) --early_rechecks_;
    if (::poll(fds.data(), fds.size(), timeout) < 0) return errno == EINTR ? 0 : errno;
    for (const auto& entry : fds)
      if (entry.revents & POLLNVAL) return EBADF;
    if (fds[2].revents & POLLERR) return EIO;
    if (fds[2].revents & (POLLIN | POLLHUP)) {
      early_rechecks_ = 2;
      return retire();
    }
    return 0;
  }
};

} // namespace nebula::posix
#endif
