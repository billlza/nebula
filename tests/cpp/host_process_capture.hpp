#pragma once

#include "cli/host_process.hpp"
#include "private_fixture_directory.hpp"

#include <atomic>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>

#if !defined(_WIN32)
#include <csignal>
#include <unistd.h>
#endif

namespace nebula::test {

// HostProcess captures raw bytes. The child writes through the native CRT
// in text mode, so the pipe contains CRLF on Windows and LF on POSIX.
inline std::string captured_line(std::string text) {
#if defined(_WIN32)
  text += "\r\n";
#else
  text += '\n';
#endif
  return text;
}

inline int write_capture_fixture(std::string_view mode, int argc, char **argv) {
#if !defined(_WIN32)
  if (mode == "term-write") {
    sigset_t mask;
    if (argc != 4 || sigemptyset(&mask) || sigaddset(&mask, SIGTERM) ||
        ::sigprocmask(SIG_BLOCK, &mask, nullptr))
      return 2;
    std::ofstream ready(argv[2], std::ios::binary);
    ready.close();
    int received = 0;
    if (!ready || ::sigwait(&mask, &received) || received != SIGTERM)
      return 3;
    // A supervisor that closes either reader before TERM can cause SIGPIPE
    // during cleanup. Only publish completion after both writes succeed.
    if (::write(STDOUT_FILENO, "x", 1) != 1 || ::write(STDERR_FILENO, "y", 1) != 1)
      return 4;
    std::filesystem::rename(argv[2], argv[3]);
    return 0;
  }
#endif
  const std::string out(8192, 'o');
  const std::string err(8192, 'e');
  if (mode == "overflow") {
    // Both pipes must exceed their caps before the parent starts reading.
    // Killing on the first overflow could otherwise preempt the second write.
    if (argc != 3)
      return 2;
    constexpr std::streamsize prefix = 32;
    std::cout.write(out.data(), prefix).flush();
    std::cerr.write(err.data(), prefix).flush();
    if (!std::cout || !std::cerr)
      return 3;
    std::ofstream ready(argv[2], std::ios::binary);
    ready.close();
    if (ready.fail())
      return 4;
    std::cout << out.substr(prefix);
    std::cerr << err.substr(prefix);
  } else if (mode == "stdout-overflow") {
    std::cout << out;
  } else if (mode == "stderr-overflow") {
    std::cerr << err;
  } else {
    return 2;
  }
  return std::cout && std::cerr ? 0 : 3;
}

using CaptureExpectation = void (*)(bool, std::string_view, int &);

inline void check_containment_report(const std::string &self, CaptureExpectation expect,
                                     int &failures) {
  cli::HostProcessRequest request;
  request.executable_path = self;
  request.arguments = {self, "containment-report"};
  request.stdout_mode = cli::HostProcessStreamMode::Capture;
  request.stderr_mode = cli::HostProcessStreamMode::Capture;
  request.max_stdout_bytes = 1024U;
  request.max_stderr_bytes = 1024U;
  request.timeout_milliseconds = 1000U;
  const cli::HostProcessResult containment = cli::run_host_process(request);
  expect(containment.succeeded() && containment.stdout_data == captured_line("contained"),
         "bounded child must start inside its containment domain", failures);
  expect(containment.containment == cli::HostProcessContainment::Confirmed,
         "successful bounded process containment must be confirmed", failures);
}

inline void check_cancellation(const std::string &self, CaptureExpectation expect, int &failures) {
  PrivateFixtureDirectory temporary("cancel");
  const auto marker = temporary.path() / "should-not-exist";
  std::atomic_bool stop{true};
  cli::HostProcessRequest request;
  request.executable_path = self;
  request.arguments = {self, "delayed-marker", marker.string()};
  request.cancellation = &stop;
  const auto invalid = cli::run_host_process(request);
  expect(!invalid.started && !invalid.infrastructure_error.empty(),
         "unbounded cancellation must fail validation", failures);

  request.timeout_milliseconds = 4000;
  const auto not_started = cli::run_host_process(request);
  expect(not_started.cancelled && !not_started.started && !not_started.completed(),
         "a cancelled request must not start a child", failures);

  stop = false;
  request.before_capture = [&] { stop = true; };
  const auto cancelled = cli::run_host_process(request);
  expect(cancelled.started && cancelled.cancelled && !cancelled.completed() && !cancelled.timed_out,
         "cancellation after spawn must be separate from success and timeout", failures);
  expect(cancelled.containment == cli::HostProcessContainment::Confirmed &&
           cancelled.infrastructure_error.empty(),
         "cancelled child must be reaped with confirmed cleanup", failures);
  std::string error;
  expect(cli::host_process_compatible_exit_code(cancelled, error) == 125 &&
           error.find("cancelled") != std::string::npos,
         "cancelled processes must retain the cancellation diagnosis", failures);
  expect(!std::filesystem::exists(marker), "cancelled child reached its delayed write", failures);
}

inline void check_capture_and_cancellation(const std::string &self, CaptureExpectation expect,
                                           int &failures) {
  check_cancellation(self, expect, failures);
  using cli::HostProcessRequest;
  using cli::HostProcessResult;
  using cli::HostProcessStreamMode;
  PrivateFixtureDirectory temporary("capture");
  const auto marker = temporary.path() / "streams-ready";
  HostProcessRequest request;
  request.executable_path = self;
  request.arguments = {self, "overflow", marker.string()};
  request.stdout_mode = HostProcessStreamMode::Capture;
  request.stderr_mode = HostProcessStreamMode::Capture;
  request.max_stdout_bytes = 17U;
  request.max_stderr_bytes = 19U;
  const auto wait_for_marker = [](const std::filesystem::path &path) {
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
    while (!std::filesystem::exists(path)) {
      if (std::chrono::steady_clock::now() >= deadline)
        throw std::runtime_error("child did not publish its capture-ready marker");
      std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
  };

#if !defined(_WIN32)
  const auto ready = temporary.path() / "term-ready";
  const auto finished = temporary.path() / "term-complete";
  auto cleanup = request;
  cleanup.arguments = {self, "term-write", ready.string(), finished.string()};
  cleanup.before_capture = [&] { wait_for_marker(ready); };
  cleanup.timeout_milliseconds = 50U;
  const auto timeout = cli::run_host_process(cleanup);
  expect(timeout.started && timeout.timed_out && timeout.infrastructure_error.empty() &&
           timeout.containment == cli::HostProcessContainment::Confirmed,
         "cleanup output must preserve the timeout and confirmed containment", failures);
  expect(std::filesystem::exists(finished) && !std::filesystem::exists(ready),
         "both capture pipes must remain connected through TERM cleanup", failures);
#endif

  request.before_capture = [&] { wait_for_marker(marker); };
  const HostProcessResult overflow = cli::run_host_process(request);
  expect(overflow.exited, "overflowing child must still be reaped", failures);
  expect(!overflow.completed(), "capture overflow must fail explicitly", failures);
  expect(overflow.stdout_limit_exceeded && overflow.stderr_limit_exceeded,
         "both capture overflow flags", failures);
  expect(overflow.stdout_data == std::string(request.max_stdout_bytes, 'o') &&
           overflow.stderr_data == std::string(request.max_stderr_bytes, 'e'),
         "capture data must remain strictly bounded", failures);
  expect(overflow.infrastructure_error.find("stdout capture exceeded") != std::string::npos &&
           overflow.infrastructure_error.find("stderr capture exceeded") != std::string::npos,
         "capture overflow diagnostics", failures);

  // Exercise immediate termination on each stream without the two-stream barrier.
  request.before_capture = {};
  for (const bool standard_out : {true, false}) {
    request.arguments = {self, standard_out ? "stdout-overflow" : "stderr-overflow"};
    const auto result = cli::run_host_process(request);
    expect(result.started && result.exited && !result.completed(),
           "single-stream overflow did not fail and reap", failures);
    expect(result.stdout_limit_exceeded == standard_out &&
             result.stderr_limit_exceeded == !standard_out,
           "single-stream overflow attributed to the wrong pipe", failures);
    expect(result.stdout_data == std::string(standard_out ? request.max_stdout_bytes : 0, 'o') &&
             result.stderr_data == std::string(standard_out ? 0 : request.max_stderr_bytes, 'e'),
           "single-stream capture did not preserve the exact prefix", failures);
    const std::string stream = standard_out ? "stdout" : "stderr";
    expect(result.infrastructure_error.find(stream + " capture exceeded") != std::string::npos,
           "missing single-stream capture overflow diagnostic", failures);
  }
}

} // namespace nebula::test
