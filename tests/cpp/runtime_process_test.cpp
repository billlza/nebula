#include "runtime/nebula_runtime.hpp"

#include <cstdio>
#include <stdexcept>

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

void check(const std::string& self) {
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
