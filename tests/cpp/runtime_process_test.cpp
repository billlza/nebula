#include "runtime/nebula_runtime.hpp"

#include <cstdio>
#include <stdexcept>
#include <sys/resource.h>

namespace {
using namespace nebula::rt;
using Clock = std::chrono::steady_clock;

void require(bool condition, const char* reason) {
  if (!condition) throw std::runtime_error(reason);
}

JsonValue json(std::string text) {
  auto value = json_parse(std::move(text));
  require(result_is_ok(value), "invalid fixture");
  return result_ok_move(value);
}

ProcessCommand command(std::string path, std::string arg) {
  return {std::move(path), json("[\"" + arg + "\"]"), "", json("[]"), true, Bytes{},
          3000, 128, 128};
}

ProcessOutput run(ProcessCommand cmd) {
  auto result = process_run(std::move(cmd));
  if (result_is_err(result)) throw std::runtime_error(result_err_ref(result));
  return result_ok_move(result);
}

int fixture(std::string_view mode) {
  if (mode == "inherit") {
    auto nested = command("/bin/sh", "");
    nested.args = json(R"json(["-c","printf '%s|%s' \"$CHECK\" \"$CHECK_MORE\""])json");
    nested.env = json(R"([{"name":"CHECK","value":"new=value"}])");
    const auto result = run(std::move(nested));
    return result.exit_code == 0 && result.stdout.data == "new=value|original" ? 0 : 52;
  }
  if (mode == "empty-input") {
    const int flags = ::fcntl(STDIN_FILENO, F_GETFL);
    if (flags < 0 || (flags & O_ACCMODE) != O_RDONLY || (flags & O_NONBLOCK)) return 43;
    char byte;
    return ::read(STDIN_FILENO, &byte, 1) == 0 ? 0 : 44;
  }
  if (mode == "hold-input") {
    // Start reading only once the direct child has been terminated.
    int gate[2];
    if (::pipe(gate) != 0) return 46;
    const auto child = ::fork();
    if (child < 0) return 47;
    if (child == 0) {
      ::alarm(5);
      ::close(gate[1]);
      char block[4096];
      if (::read(gate[0], block, 1) != 0) ::_exit(48);
      std::size_t received = 0;
      for (;;) {
        const auto n = ::read(STDIN_FILENO, block, sizeof(block));
        if (n == 0) break;
        if (n < 0) ::_exit(49);
        received += static_cast<std::size_t>(n);
      }
      const char result = received < 4 * 1024 * 1024 ? 'P' : 'F';
      ::_exit(::write(STDOUT_FILENO, &result, 1) == 1 ? 0 : 50);
    }
    ::sleep(4);
    return 51;
  }
  if (mode == "hold") {
    const auto child = ::fork();
    if (child < 0) return 30;
    if (child == 0) {
      // Keep the inherited capture open until its reader goes away.
      pollfd output{STDOUT_FILENO, 0, 0};
      ::poll(&output, 1, 5000);
      ::_exit(0);
    }
    return 0;
  }
  if (mode == "output") {
    static constexpr char chunk[4096]{'x'};
    if (::write(STDERR_FILENO, "ready", 5) != 5) return 31;
    while (::write(STDOUT_FILENO, chunk, sizeof(chunk)) > 0) {}
    return 32;
  }
  if (mode == "ignore") return 0;
  if (mode == "delayed-exit" || mode == "hang-after-eof") {
    if (::close(STDOUT_FILENO) != 0 || ::close(STDERR_FILENO) != 0) return 41;
    ::usleep(mode == "delayed-exit" ? 20000 : 800000);
    return 42;
  }
  if (mode == "closed-streams") {
    ::close(STDIN_FILENO);
    ::close(STDOUT_FILENO);
    ::close(STDERR_FILENO);
    if (run(command("/bin/cat", "-")).exit_code != 0) return 45;
    auto copy = command("/bin/cat", "");
    copy.args = json("[]");
    copy.stdin.data = "private";
    const auto output = run(std::move(copy));
    return output.stdout.data == "private" && output.exit_code == 0 ? 0 : 38;
  }
  if (mode == "auto-reap") {
    if (::signal(SIGCHLD, SIG_IGN) == SIG_ERR) return 39;
    auto denied = process_run(command("/bin/echo", "must not run"));
    return result_is_err(denied) && result_err_ref(denied).starts_with("process spawn") ? 0 : 40;
  }
  if (mode == "allocation") {
    if (std::atexit([] { std::_Exit(99); }) != 0) return 33;
    return allocation_failure_exit();
  }
  if (mode.starts_with("fd")) {
    const int fd = std::stoi(std::string(mode.substr(2)));
    return ::fcntl(fd, F_GETFD) == -1 && errno == EBADF ? 0 : 34;
  }
  if (mode.starts_with("group")) return "group" + std::to_string(::getpgrp()) == mode ? 0 : 35;
  return 36;
}

void check_exit_watch() {
  int gate[2];
  require(::pipe(gate) == 0, "create exit gate");
  const auto child = ::fork();
  require(child >= 0, "fork exit fixture");
  if (child == 0) {
    ::alarm(5);
    ::close(gate[1]);
    char byte;
    ::_exit(::read(gate[0], &byte, 1) == 0 ? 42 : 43);
  }
  ::close(gate[0]);
  // Exhaust this test process's descriptor budget while the child is
  // still gated. Timer mode must preserve ownership and never re-arm.
  rlimit original{};
  require(::getrlimit(RLIMIT_NOFILE, &original) == 0, "read descriptor budget");
  auto limited = original;
  limited.rlim_cur = 3;
  require(::setrlimit(RLIMIT_NOFILE, &limited) == 0, "limit exit descriptors");
  nebula::posix::ExitWatch timer;
  const int registered = timer.arm(child);
  const int waited = timer.wait(-1, -1, 1);
  require(::setrlimit(RLIMIT_NOFILE, &original) == 0, "restore descriptor budget");
  require(registered == 0 && waited == 0 && timer.fd() < 0 && timer.arm(child) == EINVAL,
          "descriptor pressure lost timed wait or retried registration");
  require(timer.next_wait_ms(20) == 20, "descriptor exhaustion generated a false exit hint");

  nebula::posix::ExitWatch watch;
  require(watch.arm(child) == 0, "arm exit notification");
  const int fd = watch.fd();
#if defined(__APPLE__)
  require(fd >= 0, "missing Darwin exit notification");
#elif defined(__linux__) && defined(SYS_pidfd_open)
  if (fd < 0)
    require(::syscall(SYS_pidfd_open, child, 0U) < 0 && errno == ENOSYS,
            "missing Linux exit notification");
#endif
  if (fd >= 0) {
    require(watch.next_wait_ms(20) == 20, "live child forced a shorter polling interval");
    const int flags = ::fcntl(fd, F_GETFD);
    require(fd > STDERR_FILENO && flags >= 0 && (flags & FD_CLOEXEC), "public exit descriptor");
    require(watch.wait(-1, -1, 0) == 0 && watch.fd() == fd, "early exit notification");
  }
  require(::close(gate[1]) == 0, "release exit fixture");
  if (fd >= 0) {
    const auto end = Clock::now() + std::chrono::seconds(3);
    while (watch.fd() >= 0 && Clock::now() < end)
      require(watch.wait(-1, -1, 100) == 0, "wait for exit notification");
    require(watch.fd() < 0 && ::fcntl(fd, F_GETFD) < 0 && errno == EBADF,
            "missing or retained exit notification");
    require(watch.next_wait_ms(0) == 0 && watch.wait(-1, -1, 0) == 0,
            "exit notification changed a nonblocking check");
    for (int n = 0; n < 2; ++n)
      require(watch.next_wait_ms(20) == 1 && watch.wait(-1, -1, 20) == 0,
              "lost early wait-status recheck");
    require(watch.next_wait_ms(20) == 20, "exit recheck budget was not bounded");
  }
  int status = 0;
  require(::waitpid(child, &status, 0) == child && WIFEXITED(status) && WEXITSTATUS(status) == 42,
          "notification consumed child status");
}

void check_allocation_exit(bool full) {
  int pipe_fds[2];
  require(::pipe(pipe_fds) == 0, "make diagnostic pipe");
  if (full) {
    require(::fcntl(pipe_fds[1], F_SETFL, O_NONBLOCK) == 0, "configure fixture");
    const char block[4096]{};
    while (::write(pipe_fds[1], block, sizeof(block)) > 0) {}
    require(errno == EAGAIN && ::fcntl(pipe_fds[1], F_SETFL, 0) == 0, "fill fixture");
  } else {
    ::close(pipe_fds[0]);
  }
  const auto child = ::fork();
  require(child >= 0, "fork diagnostic fixture");
  if (child == 0) {
    if (full) ::close(pipe_fds[0]);
    if (::dup2(pipe_fds[1], STDERR_FILENO) < 0) ::_exit(37);
    ::signal(SIGPIPE, SIG_DFL);
    ::alarm(3);
    allocation_failure_exit();
  }
  ::close(pipe_fds[1]);
  int status = 0;
  require(::waitpid(child, &status, 0) == child, "wait for diagnostic fixture");
  if (full) ::close(pipe_fds[0]);
  require(WIFEXITED(status) && WEXITSTATUS(status) == 71, "failed diagnostic blocked OOM exit");
}

void check_command_data() {
  auto escaped = command("/bin/sh", "");
  escaped.args = json(R"json(["-c","printf '%s|%s|%s' \"$1\" \"$PATH\" \"$EXTRA\"","sh","one\ntwo\u2603"])json");
  escaped.env = json(R"([{"n\u0061me":"PATH","value":"only=here"},{"name":"EXTRA","value":"\u03bb"}])");
  const auto decoded = run(std::move(escaped));
  require(decoded.exit_code == 0 && decoded.stdout.data == "one\ntwo☃|only=here|λ",
          "argument or environment decoding changed");

  auto isolated = command("/usr/bin/env", "");
  isolated.args = json("[]");
  isolated.inherit_env = false;
  isolated.env = json(R"([{"name":"ONLY","value":"explicit"}])");
  require(run(std::move(isolated)).stdout.data == "ONLY=explicit\n", "inherited ambient environment");

  auto invalid = command("/bin/echo", "");
  for (const char* entry : {R"([{"name":"A","value":1}])", R"([{"name":"A"}])",
                            R"([{"name":"A\u0000B","value":"c"}])", R"([{"name":"A","value":"\u0000"}])",
                            R"([{"name":"A=B","value":"c"}])"}) {
    invalid.env = json(entry);
    auto rejected = process_run(invalid);
    require(result_is_err(rejected) && result_err_ref(rejected).starts_with("process env"),
            "accepted a malformed environment");
  }
  invalid.env = json("[]");
  invalid.args = json(R"(["valid",42])");
  auto rejected = process_run(invalid);
  require(result_is_err(rejected) && result_err_ref(rejected) == "process args entries must be strings",
          "accepted a non-string argument");
}

void check_spawn_environment() {
  char retained[] = "PATH_EXTRA=keep";
  const char* base[] = {"PATH=old", retained, "PATH=duplicate", "EMPTY=", "RAW", nullptr};
  std::vector<std::string> overrides{"PATH=one", "PATH=two", "NEW=a=b"};
  posix_process::SpawnEnvironment snapshot(base, overrides);
  retained[0] = 'X';
  const std::string_view expected[] = {"PATH_EXTRA=keep", "EMPTY=", "RAW", "PATH=one",
                                       "PATH=two", "NEW=a=b"};
  auto entries = snapshot.data();
  for (auto value : expected) {
    require(*entries && *entries == value, "environment ordering, filtering or ownership changed");
    ++entries;
  }
  require(!*entries, "missing environment terminator");
  std::vector<std::string> none;
  posix_process::SpawnEnvironment empty(nullptr, none);
  require(empty.data()[0] == nullptr, "empty environment inherited values");

  std::vector<std::string> source;
  for (int i = 0; i < 256; ++i)
    source.push_back("ENTRY_" + std::to_string(i) + "=" + std::string(128, 'v'));
  std::vector<const char*> pointers;
  for (const auto& entry : source) pointers.push_back(entry.c_str());
  pointers.push_back(nullptr);
  posix_process::SpawnEnvironment many(pointers.data(), none);
  for (std::size_t i = 0; i < source.size(); ++i)
    require(many.data()[i] && many.data()[i] == source[i], "lost entry in large environment");
  require(!many.data()[source.size()], "large environment not terminated");
}

void check_input_window() {
  posix_process::Channel channel;
  require(channel.open(posix_process::Stream::Input) == 0, "open input channel");
  const auto fd = channel.parent.fd;
  const auto capacity = [fd] {
    int value = 0;
    socklen_t len = sizeof(value);
    require(::getsockopt(fd, SOL_SOCKET, SO_SNDBUF, &value, &len) == 0, "read send buffer");
    return value;
  };
  posix_process::InputWindow window;
  const auto before = capacity();
  require(window.prepare(fd, 1) == 0 && capacity() == before, "small command resized stdin");
  require(window.prepare(fd, 1024 * 1024) == 0 && capacity() >= before &&
              window.bytes > 0 && window.bytes <= 65536,
          "bulk input shrank the socket buffer or exceeded the write budget");
  require(window.prepare(-1, 1024 * 1024) == EBADF, "invalid input socket was ignored");
}

void check_deferred_input() {
  char cat[] = "/bin/cat";
  char* args[]{cat, nullptr};
  char* env[]{nullptr};
  int status = 0;
  bool timed_out = false;
  std::string output, errors;
  posix_process::Child deferred;
  require(deferred.start(cat, false, "", args, env) == 0, "start with unspecified input length");
  require(deferred.collect("later", 3000, status, timed_out, output, 64, errors, 64) == 0 &&
              !timed_out && WIFEXITED(status) && WEXITSTATUS(status) == 0 &&
              output == "later" && errors.empty(),
          "unspecified length was treated as EOF");

  posix_process::Child empty;
  require(empty.start(cat, false, "", args, env, 0) == 0, "start with empty input");
  require(empty.collect("late", 3000, status, timed_out, output, 64, errors, 64) == EINVAL,
          "silently discarded data after explicit EOF");
  require(empty.stop() == 0, "cleanup after inconsistent input");
}

void check_bulk_input() {
  std::string bytes(1024 * 1024 + 19, '\0');
  for (std::size_t i = 0; i < bytes.size(); ++i) bytes[i] = static_cast<char>(i % 251);
  for (const auto cap : {std::size_t{0}, std::size_t{65537}, bytes.size()}) {
    auto copy = command("/bin/cat", "");
    copy.args = json("[]");
    copy.stdin.data = bytes;
    copy.max_stdout_bytes = static_cast<std::int64_t>(cap);
    const auto output = run(std::move(copy));
    require(output.exit_code == 0 && !output.timed_out && output.stderr.data.empty() &&
                output.stdout.data == std::string_view(bytes).substr(0, cap),
            "lost binary data, truncated a write or failed to drain past the capture cap");
  }
}

void check(const std::string& self) {
  require(run(command(self, "empty-input")).exit_code == 0, "empty stdin was not read-only EOF");
  check_exit_watch();
  check_command_data();
  check_spawn_environment();
  auto parent = command(self, "inherit");
  parent.inherit_env = false;
  parent.env = json(R"([{"name":"CHECK","value":"old"},{"name":"CHECK_MORE","value":"original"}])");
  require(run(std::move(parent)).exit_code == 0, "nested environment override lost a prefix sibling");
  check_input_window();
  check_deferred_input();
  check_bulk_input();
  const int unrelated = ::fcntl(STDOUT_FILENO, F_DUPFD, 60);
  require(unrelated >= 60, "open inheritable descriptor");
  const auto probe = run(command(self, "fd" + std::to_string(unrelated)));
  require(::close(unrelated) == 0 && probe.exit_code == 0, "descriptor crossed exec");
  require(run(command(self, "group" + std::to_string(::getpgrp()))).exit_code == 0,
          "escaped enclosing group");

  auto env = command("sh", "");
  env.args = json(R"(["-c","printf %s $NEBULA_PROCESS_TEST"])");
  env.env = json(R"([{"name":"NEBULA_PROCESS_TEST","value":"override"}])");
  require(run(std::move(env)).stdout.data == "override", "PATH launch ignored environment");
  auto malformed = command(self, "ignore");
  malformed.args = json(R"(["ignore\u0000suffix"])");
  require(result_is_err(process_run(std::move(malformed))), "NUL truncated argument");
  require(run(command(self, "closed-streams")).exit_code == 0, "standard stream collision");
  require(run(command(self, "auto-reap")).exit_code == 0, "launched without wait ownership");
  auto input = command(self, "ignore");
  input.stdin.data.assign(2 * 1024 * 1024, 'x');
  require(run(std::move(input)).exit_code == 0, "early stdin close");
  auto blocked = command(self, "hang-after-eof");
  blocked.stdin.data.assign(1024 * 1024, 'x');
  blocked.timeout_ms = 250;
  const auto stalled = run(std::move(blocked));
  require(stalled.timed_out && stalled.signal == SIGKILL, "blocked stdin lost its deadline");
  auto output = command(self, "output");
  output.timeout_ms = 500;
  const auto busy = run(std::move(output));
  require(busy.timed_out && busy.signal == SIGKILL && busy.stdout.data.size() == 128 &&
              busy.stderr.data == "ready", "capturing output starved the deadline");
  // EOF does not imply process exit. Reap the actual exit status and
  // still enforce a deadline when neither capture can wake the parent.
  const auto delayed = run(command(self, "delayed-exit"));
  require(!delayed.timed_out && delayed.signal == 0 && delayed.exit_code == 42,
          "treated EOF as a successful exit");
  auto silent = command(self, "hang-after-eof");
  silent.timeout_ms = 250;
  const auto killed = run(std::move(silent));
  require(killed.timed_out && killed.signal == SIGKILL && killed.exit_code == -1,
          "lost timeout after EOF");
  auto inherited = command(self, "hold-input");
  inherited.stdin.data.assign(4 * 1024 * 1024, 'x');
  inherited.timeout_ms = 500;
  const auto drained = run(std::move(inherited));
  require(drained.timed_out && drained.signal == SIGKILL && drained.stdout.data == "P",
          "sent pending input to a descendant after timeout or failed to drain its response");
  auto held = command(self, "hold");
  held.timeout_ms = 500;
  const auto start = Clock::now();
  const auto stale = process_run(std::move(held));
  require(result_is_err(stale) && result_err_ref(stale).starts_with("process wait or capture") &&
              Clock::now() - start < std::chrono::seconds(3), "descendant extended capture");
  const auto failure = run(command(self, "allocation"));
  require(failure.exit_code == 71 && failure.stderr.data == "nebula: memory allocation failed\n",
          "OOM exit ran callbacks or lost writable diagnostic");
  check_allocation_exit(true);
  check_allocation_exit(false);
  require(run(command(self, "ignore")).exit_code == 0, "subsequent invocation failed");
}
} // namespace

int main(int argc, char** argv) {
  if (argc == 2) return fixture(argv[1]);
  try {
    check(argv[0]);
    return 0;
  } catch (const std::exception& ex) {
    std::fprintf(stderr, "%s\n", ex.what());
    return 1;
  }
}
