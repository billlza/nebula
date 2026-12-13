#pragma once

#include <algorithm>
#include <array>
#include <cerrno>
#include <cstddef>
#include <filesystem>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>

#include <fcntl.h>
#include <sys/stat.h>
#if defined(_WIN32)
#include <io.h>
#include <share.h>
#else
#include <unistd.h>
#endif

namespace nebula::rt::file_io {

inline constexpr char invalid_path_message[] = "file path contains a null byte";

inline bool contains_null(std::string_view path) {
  return path.find('\0') != std::string_view::npos;
}

enum class Mode { Read, Overwrite, CreateNew };

inline std::error_code io_error(int value) {
  return value ? std::error_code(value, std::generic_category())
               : std::make_error_code(std::errc::io_error);
}

// Keep the descriptor owned during allocation and report close failures on
// the normal path. Never retry close on a potentially recycled descriptor.
class File {
  int fd_ = -1;

public:
  File() = default;
  File(const File&) = delete;
  File& operator=(const File&) = delete;
  ~File() {
    if (fd_ >= 0) close();
  }

  std::error_code open(const std::filesystem::path& path, Mode mode) {
    if (fd_ >= 0) return std::make_error_code(std::errc::device_or_resource_busy);
#if defined(_WIN32)
    const int flags = mode == Mode::Read
        ? _O_RDONLY
        : _O_WRONLY | _O_CREAT | (mode == Mode::CreateNew ? _O_EXCL : _O_TRUNC);
    const auto error = ::_wsopen_s(&fd_, path.c_str(), flags | _O_BINARY | _O_NOINHERIT,
                                   mode == Mode::CreateNew ? _SH_DENYRW : _SH_DENYNO,
                                   _S_IREAD | _S_IWRITE);
    if (error != 0) return io_error(error);
#else
    const int flags = mode == Mode::Read
        ? O_RDONLY | O_NONBLOCK
        : O_WRONLY | O_CREAT | (mode == Mode::CreateNew ? O_EXCL : O_TRUNC);
    fd_ = ::open(path.c_str(), flags | O_CLOEXEC, mode == Mode::CreateNew ? 0600 : 0666);
    if (fd_ < 0) return io_error(errno);
#endif
    return {};
  }

  std::error_code close() {
    if (fd_ < 0) return std::make_error_code(std::errc::bad_file_descriptor);
    const int fd = std::exchange(fd_, -1);
#if defined(_WIN32)
    const auto status = ::_close(fd);
#else
    const auto status = ::close(fd);
#endif
    return status == 0 ? std::error_code{} : io_error(errno);
  }

  std::error_code write_all(std::string_view data) {
    if (fd_ < 0) return std::make_error_code(std::errc::bad_file_descriptor);
    while (!data.empty()) {
      // The Windows CRT takes an unsigned count and returns a signed int.
      const auto requested = std::min<std::size_t>(data.size(), 1U << 30U);
#if defined(_WIN32)
      const auto count = ::_write(fd_, data.data(), static_cast<unsigned>(requested));
#else
      const auto count = ::write(fd_, data.data(), requested);
#endif
      if (count < 0) return io_error(errno);
      if (count == 0) return std::make_error_code(std::errc::io_error);
      data.remove_prefix(static_cast<std::size_t>(count));
    }
    return {};
  }

  std::error_code read_regular(std::string& data) {
    if (fd_ < 0) return std::make_error_code(std::errc::bad_file_descriptor);
    // Recheck the opened object. The path may have changed since the stat.
#if defined(_WIN32)
    struct _stat64 status {};
    if (::_fstat64(fd_, &status) != 0) return io_error(errno);
    const bool regular = (status.st_mode & _S_IFMT) == _S_IFREG;
#else
    struct stat status {};
    if (::fstat(fd_, &status) != 0) return io_error(errno);
    const bool regular = S_ISREG(status.st_mode);
#endif
    if (!regular) return std::make_error_code(std::errc::invalid_argument);

    // Size is only a hint. A sparse or changing file can report a very large
    // length, or have data even when the reported length is zero.
    if (status.st_size > 0 && status.st_size <= 16 * 1024 * 1024)
      data.reserve(static_cast<std::size_t>(status.st_size));
    std::array<char, 64U * 1024U> buffer;
    for (;;) {
#if defined(_WIN32)
      const auto count = ::_read(fd_, buffer.data(), static_cast<unsigned>(buffer.size()));
#else
      const auto count = ::read(fd_, buffer.data(), buffer.size());
#endif
      if (count < 0) return io_error(errno);
      if (count == 0) return {};
      data.append(buffer.data(), static_cast<std::size_t>(count));
    }
  }
};

} // namespace nebula::rt::file_io
