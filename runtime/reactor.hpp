#pragma once

#include "runtime/native_socket.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <coroutine>
#include <cstdint>
#include <limits>
#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#if !defined(_WIN32)
#include <poll.h>
#if defined(__APPLE__)
#include <sys/event.h>
#else
#include <sys/epoll.h>
#endif
#endif

namespace nebula::rt {

struct IoOutcome {
  enum Kind : std::uint8_t { Pending, Ready, Closed, TimedOut, Registration, Removal, Wait, Event };
  Kind kind = Pending;
  int code = 0;

  explicit operator bool() const noexcept { return kind == Ready; }

  std::string message(const char* closed) const {
    switch (kind) {
    case Closed: return closed;
    case TimedOut: return "timeout";
    case Registration: return "socket registration failed: " + socket_error_message(code);
    case Removal: return "socket deregistration failed: " + socket_error_message(code);
    case Wait: return "socket wait failed: " + socket_error_message(code);
    case Event: return "socket event failed: " + socket_error_message(code);
    case Pending: return "socket resumed without an outcome";
    case Ready: break;
    }
    throw std::logic_error("no error for a ready socket");
  }
};

// Keep the fallible wait syscalls separate from registration and
// delivery. Tests can inject errors here while using real sockets.
struct NativeSocketWait {
#if defined(_WIN32)
  static int descriptors(WSAPOLLFD* entries, ULONG size, int timeout) {
    return ::WSAPoll(entries, size, timeout);
  }
#else
  static int descriptors(pollfd* entries, nfds_t size, int timeout) {
    return ::poll(entries, size, timeout);
  }
#if defined(__APPLE__)
  static int events(int queue, struct kevent* entries, int size, const timespec* timeout) {
    return ::kevent(queue, nullptr, 0, entries, size, timeout);
  }
#else
  static int events(int queue, epoll_event* entries, int size, int timeout) {
    return ::epoll_wait(queue, entries, size, timeout);
  }
#endif
#endif
};

// One reactor per scheduler. A waiter's outcome lives in its suspended
// frame. Enqueue only schedules continuations. They may run after this
// batch has removed the corresponding watches, never inline.
class Reactor {
public:
  enum class Interest : std::uint8_t { Read, Write };
  using Handle = std::coroutine_handle<>;
  using Clock = std::chrono::steady_clock;
  using Deadline = std::optional<Clock::time_point>;

private:
  struct Target {
    NativeSocket fd;
    Interest interest;
    IoOutcome* outcome;
  };
  using Expirations = std::multimap<Clock::time_point, Target>;
  Expirations deadlines_;
  struct Watch {
    Handle handle;
    IoOutcome* outcome;
    std::optional<Expirations::iterator> timer;
  };
  struct Mask {
    bool read, write;
    bool empty() const { return !read && !write; }
    bool operator==(const Mask&) const = default;
  };
  struct WaitSet {
    std::vector<Watch> read, write;
    Mask mask() const { return {!read.empty(), !write.empty()}; }
  };

  using Timeout = std::optional<std::chrono::milliseconds>;
  std::unordered_map<NativeSocket, WaitSet> waiters_;
  unsigned interruptions_ = 0;
  std::optional<IoOutcome> degraded_;
#if !defined(_WIN32)
  int queue_ = -1;

  void retire_queue() noexcept {
    if (queue_ >= 0) ::close(std::exchange(queue_, -1));
  }

  // The alternate backend needs no additional kernel queue. Never retry
  // an operation on a different socket or bypass a registration denial.
  void use_poll(IoOutcome why) {
    retire_queue();
    degraded_ = why;
  }

  int ensure_queue() {
    if (queue_ >= 0 || degraded_) return 0;
#if defined(__APPLE__)
    queue_ = ::kqueue();
#else
    queue_ = ::epoll_create1(EPOLL_CLOEXEC);
#endif
    if (queue_ >= 0) return 0;
    const int error = errno;
    if (error != EMFILE && error != ENFILE) return error;
    use_poll({IoOutcome::Registration, error});
    return 0;
  }
#endif

  int update(NativeSocket fd, Mask before, Mask after) {
#if defined(_WIN32)
    (void)fd;
    (void)before;
    (void)after;
#else
    if (before == after || degraded_) return 0;
#if defined(__APPLE__)
    std::array<struct kevent, 2> changes{};
    int count = 0;
    const auto change = [&](short filter, bool add) {
      auto& entry = changes[count++];
      EV_SET(&entry, static_cast<uintptr_t>(fd), filter, add ? EV_ADD | EV_ENABLE : EV_DELETE,
             0, 0, nullptr);
    };
    if (before.read != after.read) change(EVFILT_READ, after.read);
    if (before.write != after.write) change(EVFILT_WRITE, after.write);
    if (::kevent(queue_, changes.data(), count, nullptr, 0, nullptr) < 0) return errno;
#else
    epoll_event event{};
    if (after.read) event.events |= EPOLLIN;
    if (after.write) event.events |= EPOLLOUT;
    event.events |= EPOLLERR | EPOLLHUP;
    event.data.fd = fd;
    const int op = after.empty() ? EPOLL_CTL_DEL : before.empty() ? EPOLL_CTL_ADD : EPOLL_CTL_MOD;
    if (::epoll_ctl(queue_, op, fd, &event) != 0) return errno;
#endif
#endif
    return 0;
  }

  int remove(NativeSocket fd, Mask before, Mask after) {
    const int error = update(fd, before, after);
#if !defined(_WIN32)
    // A partially removed filter could keep the queue readable forever.
    // Report that failure to the owner and keep other sockets on poll.
    if (error) use_poll({IoOutcome::Removal, error});
#endif
    return error;
  }

  void finish(std::vector<Watch>& bucket, IoOutcome outcome, const auto& enqueue) {
    for (auto& watch : bucket) {
      if (watch.timer) deadlines_.erase(*watch.timer);
      *watch.outcome = outcome;
      enqueue(watch.handle);
    }
    bucket.clear();
  }

  void deliver(NativeSocket fd, Mask wake, IoOutcome status, const auto& enqueue) {
    auto it = waiters_.find(fd);
    if (it == waiters_.end()) return;
    auto& waits = it->second;
    const auto before = waits.mask();
    const Mask remaining{before.read && !wake.read, before.write && !wake.write};
    if (const int error = remove(fd, before, remaining); error && status)
      status = {IoOutcome::Removal, error};
    if (wake.read) finish(waits.read, status, enqueue);
    if (wake.write) finish(waits.write, status, enqueue);
    if (remaining.empty()) waiters_.erase(it);
  }

  // Expire only the matching operation. Other waits can share the same
  // socket and interest. All other completion paths remove their timer first.
  bool expire(Clock::time_point now, const auto& enqueue) {
    bool fired = false;
    while (!deadlines_.empty() && deadlines_.begin()->first <= now) {
      const auto timer = deadlines_.begin();
      const auto [fd, interest, outcome] = timer->second;
      auto& waits = waiters_.at(fd);
      auto& bucket = interest == Interest::Read ? waits.read : waits.write;
      const auto item = std::find_if(bucket.begin(), bucket.end(),
                                     [outcome](const Watch& w) { return w.outcome == outcome; });
      if (item == bucket.end()) throw std::logic_error("orphaned socket deadline");
      const auto before = waits.mask();
      const auto handle = item->handle;
      bucket.erase(item);
      deadlines_.erase(timer);
      const int error = remove(fd, before, waits.mask());
      if (waits.mask().empty()) waiters_.erase(fd);
      *outcome = error ? IoOutcome{IoOutcome::Removal, error} : IoOutcome{IoOutcome::TimedOut};
      enqueue(handle);
      fired = true;
    }
    return fired;
  }

  static int milliseconds(Timeout timeout) {
    if (!timeout) return -1;
    return static_cast<int>(std::clamp<std::int64_t>(timeout->count(), 0, std::numeric_limits<int>::max()));
  }

  template <class Wait>
  int poll_sockets(Timeout timeout, const auto& enqueue) {
#if defined(_WIN32)
    using Descriptor = WSAPOLLFD;
#else
    using Descriptor = pollfd;
#endif
    std::vector<Descriptor> sockets;
    sockets.reserve(waiters_.size());
    for (const auto& [fd, waits] : waiters_) {
      Descriptor item{};
      item.fd = fd;
      if (!waits.read.empty()) item.events |= POLLRDNORM;
      if (!waits.write.empty()) item.events |= POLLWRNORM;
      sockets.push_back(item);
    }
#if defined(_WIN32)
    const int rc = Wait::descriptors(sockets.data(), static_cast<ULONG>(sockets.size()), milliseconds(timeout));
#else
    const int rc = Wait::descriptors(sockets.data(), sockets.size(), milliseconds(timeout));
#endif
    if (rc < 0) return last_socket_error_code();
    if (rc == 0) return 0;
    for (const auto& item : sockets) {
      if (!item.revents) continue;
      const bool terminal = (item.revents & (POLLERR | POLLHUP | POLLNVAL)) != 0;
      const Mask wake{terminal || (item.revents & POLLRDNORM) != 0,
                      terminal || (item.revents & POLLWRNORM) != 0};
#if defined(_WIN32)
      constexpr int invalid = WSAENOTSOCK;
#else
      constexpr int invalid = EBADF;
#endif
      const auto status = (item.revents & POLLNVAL) ? IoOutcome{IoOutcome::Event, invalid}
                                                    : IoOutcome{IoOutcome::Ready};
      deliver(item.fd, wake, status, enqueue);
    }
    return 0;
  }

#if !defined(_WIN32)
  template <class Wait>
  int poll_queue(Timeout timeout, const auto& enqueue) {
    constexpr int batch = 64;
#if defined(__APPLE__)
    struct kevent events[batch];
    timespec ts{};
    if (timeout) {
      const auto ms = milliseconds(timeout);
      ts.tv_sec = ms / 1000;
      ts.tv_nsec = (ms % 1000) * 1000000L;
    }
    const int rc = Wait::events(queue_, events, batch, timeout ? &ts : nullptr);
    if (rc < 0) return errno;
    for (int i = 0; i < rc; ++i) {
      const auto& event = events[i];
      const bool failed = (event.flags & EV_ERROR) != 0;
      const bool eof = (event.flags & EV_EOF) != 0;
      const Mask wake{failed || eof || event.filter == EVFILT_READ,
                      failed || event.filter == EVFILT_WRITE};
      const auto status = failed ? IoOutcome{IoOutcome::Event, static_cast<int>(event.data)}
                                 : IoOutcome{IoOutcome::Ready};
      deliver(static_cast<NativeSocket>(event.ident), wake, status, enqueue);
    }
#else
    epoll_event events[batch];
    const int rc = Wait::events(queue_, events, batch, milliseconds(timeout));
    if (rc < 0) return errno;
    for (int i = 0; i < rc; ++i) {
      const auto flags = events[i].events;
      const bool terminal = (flags & (EPOLLERR | EPOLLHUP)) != 0;
      const Mask wake{terminal || (flags & EPOLLIN) != 0, terminal || (flags & EPOLLOUT) != 0};
      deliver(events[i].data.fd, wake, {IoOutcome::Ready}, enqueue);
    }
#endif
    return 0;
  }
#endif

public:
  Reactor() = default;
  Reactor(const Reactor&) = delete;
  Reactor& operator=(const Reactor&) = delete;
  ~Reactor() {
#if !defined(_WIN32)
    retire_queue();
#endif
  }

  bool has_waiters() const { return !waiters_.empty(); }
  const std::optional<IoOutcome>& degradation() const { return degraded_; }

  [[nodiscard]] bool add_waiter(NativeSocket fd, Interest interest, Handle handle, IoOutcome& result,
                                Deadline deadline = std::nullopt) {
    if (!native_socket_valid(fd)) {
      result = {IoOutcome::Closed};
      return false;
    }
#if !defined(_WIN32)
    if (const int error = ensure_queue()) {
      result = {IoOutcome::Registration, error};
      return false;
    }
#endif
    auto& waits = waiters_[fd];
    const auto before = waits.mask();
    auto& bucket = interest == Interest::Read ? waits.read : waits.write;
    const auto previous_size = bucket.size();
    try {
      bucket.push_back({handle, &result, std::nullopt});
      if (deadline)
        bucket.back().timer = deadlines_.emplace(*deadline, Target{fd, interest, &result});
    } catch (...) {
      if (bucket.size() != previous_size) bucket.pop_back();
      if (before.empty()) waiters_.erase(fd);
      throw;
    }
    if (const int error = update(fd, before, waits.mask())) {
      if (bucket.back().timer) deadlines_.erase(*bucket.back().timer);
      bucket.pop_back();
      if (before.empty()) waiters_.erase(fd);
      result = {IoOutcome::Registration, error};
      return false;
    }
    return true;
  }

  [[nodiscard]] int cancel(NativeSocket fd, const auto& enqueue) {
    auto node = waiters_.extract(fd);
    if (node.empty()) return 0;
    auto& waits = node.mapped();
    const int error = remove(fd, waits.mask(), {});
    finish(waits.read, {IoOutcome::Closed}, enqueue);
    finish(waits.write, {IoOutcome::Closed}, enqueue);
    return error;
  }

  template <class Wait = NativeSocketWait>
  void poll(Timeout timeout, const auto& enqueue) {
    if (!has_waiters()) return;
    if (!deadlines_.empty()) {
      const auto now = Clock::now();
      if (expire(now, enqueue)) {
        if (!has_waiters()) return;
        // A stream of expirations must not starve unrelated ready sockets.
        timeout = std::chrono::milliseconds{0};
      } else {
        const auto delay = std::chrono::ceil<std::chrono::milliseconds>(deadlines_.begin()->first - now);
        if (!timeout || delay < *timeout) timeout = delay;
      }
    }
#if defined(_WIN32)
    const int error = poll_sockets<Wait>(timeout, enqueue);
#else
    const int error = degraded_ ? poll_sockets<Wait>(timeout, enqueue) : poll_queue<Wait>(timeout, enqueue);
#endif
    if (!error) {
      if (!deadlines_.empty()) expire(Clock::now(), enqueue);
      interruptions_ = 0;
      return;
    }
    // Let the scheduler reconsider timers on each interrupt. A persistent
    // failure must wake waiters with an error instead of spinning forever.
    constexpr unsigned max_interruptions = 8;
    if (socket_error_is_interrupted(error) && ++interruptions_ <= max_interruptions) return;
    interruptions_ = 0;
#if !defined(_WIN32)
    // A lost queue or temporary kernel resource shortage does not
    // invalidate the sockets. Preserve their wait lists, then let the
    // scheduler recompute its deadline before using the other backend.
    if (!degraded_ && (error == EBADF || error == ENOMEM || error == EAGAIN)) {
      if (error == EBADF) queue_ = -1;
      use_poll({IoOutcome::Wait, error});
      return;
    }
    retire_queue();
#endif
    for (auto& [fd, waits] : waiters_) {
      finish(waits.read, {IoOutcome::Wait, error}, enqueue);
      finish(waits.write, {IoOutcome::Wait, error}, enqueue);
    }
    waiters_.clear();
  }
};

} // namespace nebula::rt
