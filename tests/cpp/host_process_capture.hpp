#pragma once

#include "cli/host_process.hpp"
#include "private_fixture_directory.hpp"

#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>

namespace nebula::test {

// Both pipes must already exceed their caps before the parent starts reading.
// Otherwise killing a child on its first overflow may preempt the second write.
inline int write_capture_fixture(std::string_view mode, int argc, char **argv) {
  const std::string out(8192, 'o');
  const std::string err(8192, 'e');
  if (mode == "overflow") {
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

inline void check_capture_limits(const std::string &self, CaptureExpectation expect, int &failures) {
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
  request.before_capture = [&] {
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
    while (!std::filesystem::exists(marker)) {
      if (std::chrono::steady_clock::now() >= deadline)
        throw std::runtime_error("child did not publish its capture-ready marker");
      std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
  };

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
