#include "runtime/nebula_runtime.hpp"

#include <cstdio>
#include <stdexcept>
#if !defined(_WIN32)
#include <sys/resource.h>
#endif

namespace {
using namespace nebula::rt;
using namespace std::chrono_literals;

void require(bool condition, const char* message) {
  if (!condition) throw std::runtime_error(message);
}

template <typename T>
T checked(Result<T, std::string> result) {
  if (result_is_err(result)) throw std::runtime_error(result_err_move(result));
  if constexpr (!std::is_void_v<T>) return result_ok_move(result);
}

template <typename T>
void closed(const Result<T, std::string>& result, const char* expected = "stream is closed") {
  require(result_is_err(result), "local close became success or EOF");
  if (result_err_ref(result) != expected) throw std::runtime_error(result_err_ref(result));
}

struct Channel {
  TcpStream input, output;

  Channel() {
    auto pair = checked(create_wake_socket_pair());
    SocketHandle reader(pair.reader), writer(pair.writer);
    input.handle = std::make_shared<SocketHandle>(std::move(reader));
    output.handle = std::make_shared<SocketHandle>(std::move(writer));
  }

  void send_byte() const {
    require(::send(output.handle->fd, "x", 1, socket_send_flags()) == 1, "failed to send byte");
  }

  void await_readable() const {
#if defined(_WIN32)
    WSAPOLLFD descriptor{input.handle->fd, POLLRDNORM, 0};
    const int count = ::WSAPoll(&descriptor, 1, 3000);
#else
    pollfd descriptor{input.handle->fd, POLLRDNORM, 0};
    const int count = ::poll(&descriptor, 1, 3000);
#endif
    require(count == 1 && (descriptor.revents & POLLRDNORM), "fixture did not become readable");
  }
};

Future<void> close_active() {
  Channel a, b;
  auto alias = a.input;
  require(stream_read_capacity(INT64_MAX) == 65536 && stream_read_capacity(42) == 42,
          "unbounded stream allocation");
  auto first = spawn(read_stream(a.input, INT64_MAX));
  auto second = spawn(read_stream(alias, 1));
  auto independent = spawn(read_stream(b.input, 1));
  co_await yield_now();
  auto& reactor = current_scheduler().reactor();
  require(reactor.has_waiters() && !first.ready() && !second.ready() && !independent.ready(),
          "missing pending reads");
  checked(stream_close(alias));
  checked(stream_close(a.input));
  closed(co_await first);
  closed(co_await second);
  require(!independent.ready() && reactor.has_waiters(), "cancel leaked to other socket");
  b.send_byte();
  require(checked(co_await independent).data == "x", "healthy stream lost payload");
  checked(stream_close(b.output));
  require(checked(co_await read_stream(b.input, 1)).data.empty(), "peer EOF lost");
  require(!reactor.has_waiters(), "stale read registration");

  Channel http;
  checked(co_await write_stream_all(http.output, Bytes{"GET / HTTP/1.1\r\n"}));
  auto partial = spawn(read_http_request_frame(http.input.handle, 1024, 1024));
  co_await yield_now();
  require(reactor.has_waiters() && !partial.ready(), "missing partial HTTP wait");
  checked(stream_close(http.input));
  closed(co_await partial);
}

Future<void> close_after_ready() {
  Channel a;
  auto pending = spawn(read_stream(a.input, 1));
  co_await yield_now();
  auto& scheduler = current_scheduler();
  a.send_byte();
  int wakeups = 0;
  scheduler.reactor().poll(3000ms, [&](auto handle) {
    ++wakeups;
    scheduler.schedule_handle(handle);
  });
  require(wakeups == 1 && !pending.ready(), "missing queued read");
  checked(stream_close(a.input));
  Channel replacement;
  replacement.send_byte();
  closed(co_await pending);
  require(checked(co_await read_stream(replacement.input, 1)).data == "x", "stale reader stole data");
}

Future<void> close_listener() {
  auto listener = checked(co_await bind_listener(checked(ipv4("127.0.0.1", 0))));
  auto accepting = spawn(accept_stream(listener));
  auto timed = spawn(accept_stream_timeout(listener, 30000));
  co_await yield_now();
  require(current_scheduler().reactor().has_waiters() && !accepting.ready() && !timed.ready(),
          "missing pending accepts");
  checked(listener_close(listener));
  checked(listener_close(listener));
  closed(co_await accepting, "listener is closed");
  closed(co_await timed, "listener is closed");
}

Future<void> timed_accepts() {
  auto listener = checked(co_await bind_listener(checked(ipv4("127.0.0.1", 0))));
  auto pending = spawn(accept_stream_timeout(listener, INT64_MAX));
  const auto start = Scheduler::Clock::now();
  auto expired = co_await accept_stream_timeout(listener, 20);
  require(result_is_err(expired) && result_err_ref(expired) == "timeout" &&
              Scheduler::Clock::now() - start >= 20ms, "premature or missing deadline");
  require(!pending.ready(), "timeout cancelled another accept");
  auto client = checked(co_await connect_stream(checked(listener_local_addr(listener))));
  auto accepted = checked(co_await pending);
  checked(co_await write_stream_all(client, Bytes{"x"}));
  require(checked(co_await read_stream(accepted, 1)).data == "x", "timed accept lost transfer");
  require(!current_scheduler().reactor().has_waiters(), "timed accept left a waiter");
}

Future<void> busy_scheduler() {
  Channel a;
  auto pending = spawn(read_stream(a.input, 1));
  co_await yield_now();
  require(current_scheduler().reactor().has_waiters(), "read did not suspend");
  a.send_byte();
  a.await_readable();
  // Count cooperative turns after readiness, independent of host speed.
  for (int i = 0; i < 256 && !pending.ready(); ++i) co_await YieldAwaitable{};
  require(pending.ready(), "a yielding task starved I/O");
  require(checked(co_await pending).data == "x", "read after yield lost payload");
}

Future<void> resolver_failure() {
  Channel pair;
  auto unrelated = spawn(read_stream(pair.input, 1));
  auto failed = co_await run_resolver(ResolveTask{[]() -> Result<SocketAddr, std::string> {
    throw std::runtime_error("resolver stopped");
  }});
  require(result_is_err(failed) && result_err_ref(failed) == "resolver worker failed: resolver stopped",
          "worker exception did not reach caller");
  pair.send_byte();
  require(checked(co_await unrelated).data == "x", "resolver failure disrupted reader");
  auto address = checked(co_await resolve_socketaddr("127.0.0.1", 8042));
  require(checked(socket_addr_port_value(address)) == 8042, "next resolution failed");
}

void simultaneous_deadline_and_read() {
  Reactor reactor;
  Channel a, b;
  b.send_byte();
  b.await_readable();
  IoOutcome expired, ready;
  require(reactor.add_waiter(a.input.handle->fd, Reactor::Interest::Read, std::noop_coroutine(),
                             expired, Reactor::Clock::now()), "missing deadline");
  require(reactor.add_waiter(b.input.handle->fd, Reactor::Interest::Read, std::noop_coroutine(),
                             ready, socket_deadline(30000)), "missing live reader");
  int count = 0;
  reactor.poll(3000ms, [&](auto) { ++count; });
  require(count == 2 && expired.kind == IoOutcome::TimedOut && ready && !reactor.has_waiters(),
          "expiration starved unrelated readiness");
}

void cancel_both_interests() {
  Reactor reactor;
  Channel pair;
  const auto fd = pair.input.handle->fd;
  IoOutcome input, output;
  require(reactor.add_waiter(fd, Reactor::Interest::Read, std::noop_coroutine(), input,
                             socket_deadline(1)), "read registration");
  require(reactor.add_waiter(fd, Reactor::Interest::Write, std::noop_coroutine(), output,
                             socket_deadline(1)), "write registration");
  int count = 0;
  const auto enqueue = [&](auto) { ++count; };
  require(reactor.cancel(fd, enqueue) == 0 && reactor.cancel(fd, enqueue) == 0, "cancel failed");
  reactor.poll(0ms, enqueue);
  require(count == 2 && input.kind == IoOutcome::Closed && output.kind == IoOutcome::Closed &&
              !reactor.has_waiters(), "cancel must complete each direction exactly once");
}

// Inject only failure. Registrations, recovery, transfers and the final
// success always use the native backend.
struct FailedWait {
  static int descriptors(auto...) {
#if defined(_WIN32)
    WSASetLastError(WSAEINVAL);
#else
    errno = EINVAL;
#endif
    return -1;
  }

#if !defined(_WIN32)
  static int events(auto...) {
    errno = ENOMEM;
    return -1;
  }
#endif
};

void backend_failure() {
  Channel a, b;
  Reactor reactor;
  IoOutcome first, second;
  const auto add = [&](const Channel& pair, auto& outcome) {
    return reactor.add_waiter(pair.input.handle->fd, Reactor::Interest::Read,
                              std::noop_coroutine(), outcome, socket_deadline(30000));
  };
  require(add(a, first) && add(b, second), "missing independent watches");
  int count = 0;
  const auto enqueue = [&](auto) { ++count; };
  reactor.poll(0ms, enqueue);
  require(count == 0 && reactor.has_waiters(), "timeout delivered a failure");
#if !defined(_WIN32)
  reactor.poll<FailedWait>(0ms, enqueue);
  require(count == 0 && reactor.degradation() && reactor.degradation()->kind == IoOutcome::Wait &&
              reactor.degradation()->code == ENOMEM, "queue loss discarded watches");
  a.send_byte();
  reactor.poll(3000ms, enqueue);
  require(count == 1 && first && second.kind == IoOutcome::Pending, "wrong wake after queue loss");
  require(checked(block_on(read_stream(a.input, 1))).data == "x", "lost data after queue loss");
  first = {};
  require(add(a, first), "cannot register during degradation");
  count = 0;
  constexpr int expected = EINVAL;
#else
  constexpr int expected = WSAEINVAL;
#endif
  reactor.poll<FailedWait>(0ms, enqueue);
  require(count == 2 && !reactor.has_waiters(), "failed wait was retried or left a stale watch");
  for (auto result : {first, second})
    require(result.kind == IoOutcome::Wait && result.code == expected, "missing wait diagnostic");
  IoOutcome next;
  require(add(b, next), "registration after backend failure");
  b.send_byte();
  reactor.poll(3000ms, enqueue);
  require(count == 3 && next && !reactor.has_waiters(), "subsequent native wait failed");
}

#if !defined(_WIN32)
Future<void> close_backpressured_stream() {
  Channel pair;
  const int capacity = 4096;
  require(::setsockopt(pair.output.handle->fd, SOL_SOCKET, SO_SNDBUF, &capacity, sizeof(capacity)) == 0,
          "cannot limit fixture send buffer");
  auto writing = spawn(write_stream_all(pair.output, Bytes{std::string(1024 * 1024, 'x')}));
  auto reading = spawn(read_stream(pair.output, 1));
  co_await yield_now();
  require(!writing.ready() && !reading.ready() && current_scheduler().reactor().has_waiters(),
          "expected backpressure and a pending read on one socket");
  checked(stream_close(pair.output));
  closed(co_await writing);
  closed(co_await reading);
  require(!current_scheduler().reactor().has_waiters(), "write or read remained registered");
}

struct InterruptedWait : NativeSocketWait {
  static int events(auto...) {
    errno = EINTR;
    return -1;
  }
};

void bounded_interruptions() {
  Channel pair;
  Reactor reactor;
  IoOutcome outcome;
  require(reactor.add_waiter(pair.input.handle->fd, Reactor::Interest::Read,
                             std::noop_coroutine(), outcome), "missing interrupted watch");
  int count = 0;
  const auto enqueue = [&](auto) { ++count; };
  for (int i = 0; i < 8; ++i) reactor.poll<InterruptedWait>(0ms, enqueue);
  require(count == 0 && reactor.has_waiters(), "interruption finished too soon");
  reactor.poll<InterruptedWait>(0ms, enqueue);
  require(count == 1 && !reactor.has_waiters() && outcome.kind == IoOutcome::Wait && outcome.code == EINTR,
          "persistent interruptions did not terminate the wait");
}

void damaged_registration() {
  Reactor reactor;
  Channel healthy, damaged;
  IoOutcome good, bad, rejected;
  const auto add = [&](int fd, auto& outcome) {
    return reactor.add_waiter(fd, Reactor::Interest::Read, std::noop_coroutine(), outcome);
  };
  require(add(healthy.input.handle->fd, good), "missing independent watch");
  int stale = ::dup(healthy.input.handle->fd);
  require(stale >= 0 && ::close(stale) == 0, "could not prepare stale descriptor");
  require(!add(stale, rejected) && rejected.kind == IoOutcome::Registration && rejected.code == EBADF,
          "failed registration was published");
  require(add(damaged.input.handle->fd, bad), "missing second watch");
  const auto fd = std::exchange(damaged.input.handle->fd, kInvalidNativeSocket);
  require(::close(fd) == 0, "could not retire descriptor");
  int count = 0;
  const auto enqueue = [&](auto) { ++count; };
  // kqueue has already removed the filter during close. epoll_ctl
  // validates the retired descriptor before looking up its interest.
#if defined(__APPLE__)
  constexpr int removal_error = ENOENT;
#else
  constexpr int removal_error = EBADF;
#endif
  require(reactor.cancel(fd, enqueue) == removal_error && bad.kind == IoOutcome::Closed && count == 1,
          "deregister failure lost cancellation");
  require(reactor.degradation() && reactor.degradation()->kind == IoOutcome::Removal &&
              reactor.degradation()->code == removal_error,
          "missing removal diagnostic");
  healthy.send_byte();
  reactor.poll(3000ms, enqueue);
  require(count == 2 && good.kind == IoOutcome::Ready && !reactor.has_waiters(),
          "other watch lost after queue retirement");
}

Future<void> pressure(Channel& pair) {
  auto expired = co_await IoAwaitable{pair.input.handle, Reactor::Interest::Read, socket_deadline(5)};
  require(expired.kind == IoOutcome::TimedOut, "fallback did not enforce deadline");
  auto pending = spawn(read_stream(pair.input, 1));
  co_await yield_now();
  auto& reactor = current_scheduler().reactor();
  require(reactor.has_waiters() && reactor.degradation() &&
              reactor.degradation()->kind == IoOutcome::Registration && reactor.degradation()->code == EMFILE,
          "expected queue creation to hit the descriptor limit");
  co_await sleep(Duration{1});
  pair.send_byte();
  require(checked(co_await pending).data == "x", "poll did not preserve existing connection");
  require(!reactor.has_waiters(), "poll left a stale watch");
}

void descriptor_pressure() {
  Channel pair;
  rlimit original{};
  require(::getrlimit(RLIMIT_NOFILE, &original) == 0, "getrlimit failed");
  auto bounded = original;
  bounded.rlim_cur = std::min<rlim_t>(original.rlim_cur, 64);
  std::vector<SocketHandle> files;
  files.reserve(64);
  require(::setrlimit(RLIMIT_NOFILE, &bounded) == 0, "setrlimit failed");
  // Only this test process is constrained. Never change the hard limit.
  while (files.size() <= 64) {
    const int fd = ::open("/dev/null", O_RDONLY);
    if (fd < 0) break;
    files.emplace_back(fd);
  }
  require(errno == EMFILE && files.size() <= 64, "expected process-local descriptor exhaustion");
  block_on(pressure(pair));
  files.clear();
  require(::setrlimit(RLIMIT_NOFILE, &original) == 0, "restore limit failed");
}
#endif
} // namespace

int main() {
  try {
    block_on(close_active());
    block_on(close_after_ready());
    block_on(close_listener());
    block_on(timed_accepts());
    block_on(busy_scheduler());
    block_on(resolver_failure());
    simultaneous_deadline_and_read();
    cancel_both_interests();
    backend_failure();
#if !defined(_WIN32)
    block_on(close_backpressured_stream());
    bounded_interruptions();
    damaged_registration();
    descriptor_pressure();
#endif
    block_on(busy_scheduler());
    return 0;
  } catch (const std::exception& error) {
    std::fprintf(stderr, "reactor test failed: %s\n", error.what());
    return 1;
  }
}
