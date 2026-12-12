#pragma once

#include <cerrno>
#include <cstdlib>
#include <filesystem>
#include <initializer_list>
#include <iostream>
#include <string>
#include <system_error>
#include <utility>

#if defined(_WIN32)
#include <process.h>
#else
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace nebula::test {

// Create every component explicitly. A restrictive leaf does not make a
// group-writable intermediate directory suitable for a trusted toolchain.
inline void create_fixture_directories(std::initializer_list<std::filesystem::path> directories,
                                       std::error_code &error) {
  error.clear();
  for (const auto &path : directories) {
#if defined(_WIN32)
    if (!std::filesystem::create_directory(path, error)) {
      if (!error)
        error = std::make_error_code(std::errc::file_exists);
      return;
    }
#else
    if (::mkdir(path.c_str(), S_IRWXU) != 0) {
      error = std::error_code(errno, std::generic_category());
      return;
    }
#endif
  }
}

class PrivateFixtureDirectory final {
public:
  explicit PrivateFixtureDirectory(const std::string &name) {
    const auto prefix = std::filesystem::temp_directory_path() / ("nebula-" + name + "-");
#if defined(_WIN32)
    for (unsigned attempt = 0; attempt < 128; ++attempt) {
      path_ = prefix;
      path_ += std::to_string(::_getpid()) + "-" + std::to_string(attempt);
      std::error_code error;
      create_fixture_directories({path_}, error);
      if (!error)
        return;
      if (error != std::errc::file_exists)
        throw std::filesystem::filesystem_error("create test directory", path_, error);
    }
    throw std::filesystem::filesystem_error("allocate unique test directory", prefix,
                                            std::make_error_code(std::errc::file_exists));
#else
    auto pattern = prefix.string() + "XXXXXX";
    if (::mkdtemp(pattern.data()) == nullptr)
      throw std::filesystem::filesystem_error("mkdtemp", prefix,
                                              std::error_code(errno, std::generic_category()));
    path_ = std::move(pattern);
#endif
  }

  PrivateFixtureDirectory(const PrivateFixtureDirectory &) = delete;
  PrivateFixtureDirectory &operator=(const PrivateFixtureDirectory &) = delete;

  ~PrivateFixtureDirectory() {
    std::error_code error;
    std::filesystem::remove_all(path_, error);
    if (error) {
      std::cerr << "could not remove test directory " << path_ << ": " << error.message() << '\n';
      std::exit(EXIT_FAILURE);
    }
  }

  [[nodiscard]] const std::filesystem::path &path() const noexcept { return path_; }

private:
  std::filesystem::path path_;
};

} // namespace nebula::test
