#pragma once

#include "cli/tool_lookup.hpp"

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <optional>
#include <string>
#include <string_view>

namespace nebula::test {

#if defined(__APPLE__) && (defined(__x86_64__) || defined(__arm64__))
#if defined(__x86_64__)
inline constexpr std::string_view kHostArch = "x86_64";
inline constexpr std::string_view kOtherArch = "arm64";
#else
inline constexpr std::string_view kHostArch = "arm64";
inline constexpr std::string_view kOtherArch = "x86_64";
#endif

// Model the driver of the opposite default architecture. Probe commands
// and the later execution must all use the selected slice.
inline std::optional<int> check_darwin_driver(std::string_view name, int argc, char **argv) {
  if (!name.starts_with("darwin-") || argc < 2 || std::string_view(argv[1]) == "--version")
    return std::nullopt;
  if (argc == 2 && std::string_view(argv[1]) == "-dumpmachine") {
    std::cout << kOtherArch << "-apple-darwin25.0.0\n";
    return 0;
  }
  if (name == "darwin-default") {
    if (std::string_view(argv[1]) == "-arch")
      return 95;
    return std::nullopt;
  }
  if (argc < 4 || std::string_view(argv[1]) != "-arch" || std::string_view(argv[2]) != kHostArch)
    return 93;
  if (name == "darwin-reject")
    return 94;
  if (std::string_view(argv[3]) == "-dumpmachine") {
    std::cout << (name == "darwin-ignore" ? kOtherArch : kHostArch) << "-apple-darwin25.0.0\n";
    return 0;
  }
  return std::nullopt;
}
#endif

inline int fake_tool_main(int argc, char **argv) {
  if (argc <= 0 || argv == nullptr || argv[0] == nullptr)
    return 85;
  const std::filesystem::path self_path{std::string(argv[0])};
  std::ofstream query_marker(self_path.string() + ".query-ran", std::ios::binary | std::ios::app);
  query_marker.put('q');
  query_marker.close();
  if (query_marker.fail())
    return 84;
  char stdin_byte = '\0';
  if (std::cin.get(stdin_byte))
    return 90;
  if (!std::cin.eof())
    return 91;
#if defined(__APPLE__) && (defined(__x86_64__) || defined(__arm64__))
  if (auto outcome = check_darwin_driver(self_path.filename().string(), argc, argv))
    return *outcome;
#endif
  if (argc == 4 && std::string_view(argv[1]) == "t" && std::string_view(argv[3]) == "probe.o") {
    std::cout << (self_path.filename().string().starts_with("missing-member-archiver")
                    ? "other.o\n"
                    : "probe.o\n");
    return 0;
  }
  if (argc == 4 && std::string_view(argv[1]) == "rcs") {
    if (self_path.filename().string().starts_with("broken-archiver"))
      return 86;
    std::error_code error;
    if (!std::filesystem::is_regular_file(std::filesystem::path(argv[3]), error) || error)
      return 87;
    std::ofstream archive(std::filesystem::path(argv[2]), std::ios::binary | std::ios::trunc);
    archive << (self_path.filename().string().starts_with("bad-magic-archiver") ? "not-archive"
                                                                                : "!<arch>\nprobe");
    archive.close();
    if (self_path.filename().string().starts_with("warning-archiver"))
      std::cerr << "unexpected archiver warning\n";
    return archive.fail() ? 88 : 0;
  }
  for (int index = 1; index + 1 < argc; ++index) {
    if (std::string_view(argv[index]) != "-o")
      continue;
    const bool compile_only = std::any_of(argv + 1, argv + argc, [](const char *argument) {
      return std::string_view(argument) == "-c";
    });
    if (!compile_only)
      break;
    std::ofstream object(std::filesystem::path(argv[index + 1]),
                         std::ios::binary | std::ios::trunc);
    if (!self_path.filename().string().starts_with("empty-object-compiler"))
      object << "fake-object";
    object.close();
    return object.fail() ? 89 : 0;
  }
  for (int index = 1; index < argc; ++index) {
    const std::string_view argument(argv[index]);
    if (argument == "--version") {
      if (self_path.filename().string().starts_with("fake-archiver"))
        return 92;
      std::cout << "fake clang version 1.0\n";
      return 0;
    }
    if (argument == "-dumpmachine") {
      std::cout << "x86_64-fake-nebula\n";
      return 0;
    }
    if (argument == "-print-prog-name=ld") {
      const std::optional<std::filesystem::path> linker = find_executable_on_path("ld");
      if (!linker.has_value())
        return 81;
      std::cout << linker->string() << '\n';
      return 0;
    }
    if (argument == "--verify-epoch") {
      const char *epoch = std::getenv("SOURCE_DATE_EPOCH");
      return epoch != nullptr && std::string_view(epoch) == "1" ? 0 : 83;
    }
    if (argument == "-fsyntax-only")
      return 0;
  }
  return 82;
}

} // namespace nebula::test
