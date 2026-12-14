#include "cli/staged_file.hpp"

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <limits>
#include <system_error>

#if !defined(_WIN32)
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace nebula::cli {
namespace {

namespace fs = std::filesystem;

#if defined(_WIN32)
std::string windows_error(unsigned long error) {
  return std::system_category().message(static_cast<int>(error));
}
#endif

bool finish_failed_write(ExclusiveStagedFileWriter &output, std::string &detail) {
  std::string close_detail;
  if (!output.close(close_detail))
    detail += "; " + close_detail;
  return false;
}

} // namespace

std::error_code create_output_directories(const fs::path &path) {
  std::error_code error;
#if defined(_WIN32)
  fs::create_directories(path, error);
  return error;
#else
  if (path.empty())
    return std::make_error_code(std::errc::no_such_file_or_directory);
  if (fs::is_directory(path, error))
    return {};
  if (!error)
    return std::make_error_code(std::errc::not_a_directory);
  if (error != std::errc::no_such_file_or_directory)
    return error;

  // create_directories uses 0777 on POSIX. A permissive umask would let
  // another user write a new component before the transaction checks it.
  fs::path current;
  for (const auto &part : path) {
    current /= part;
    const auto state = fs::status(current, error);
    if (fs::is_directory(state))
      continue;
    if (state.type() != fs::file_type::not_found)
      return error ? error : std::make_error_code(std::errc::not_a_directory);
    if (::mkdir(current.c_str(), 0755) == 0)
      continue;
    const int cause = errno;
    if (cause == EEXIST && fs::is_directory(current, error))
      continue; // A concurrent creator won. The same trust checks still apply.
    return {cause, std::generic_category()};
  }
  return {};
#endif
}

bool write_new_project_file(const fs::path &path, std::string_view contents, std::string &detail) {
  if (path.has_parent_path()) {
    if (const auto error = create_output_directories(path.parent_path())) {
      detail = "failed to prepare project directory: " + error.message();
      return false;
    }
  }
  return write_new_regular_file(path, contents, detail, StagedFileKind::GeneratedSource);
}

#if !defined(_WIN32)
int open_staged_for_sealing(const fs::path &path, std::uint64_t directory_device,
                            std::uint64_t directory_file, std::string &detail) {
  // A linker can inherit a group-writable umask. Bind its output under the
  // original private directory before changing any mode or recording a digest.
  detail.clear();
  const auto filename = path.filename();
  constexpr int flags = O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK;
  const int parent = ::open(path.parent_path().c_str(), flags | O_DIRECTORY);
  if (parent < 0) {
    detail = "could not open staging directory: " + std::string(std::strerror(errno));
    return -1;
  }
  struct stat directory{};
  int file = -1;
  if (::fstat(parent, &directory) != 0) {
    detail = "could not inspect staging directory: " + std::string(std::strerror(errno));
  } else if (static_cast<std::uint64_t>(directory.st_dev) != directory_device ||
             static_cast<std::uint64_t>(directory.st_ino) != directory_file ||
             directory.st_uid != ::geteuid() || (directory.st_mode & (S_IRWXG | S_IRWXO)) != 0) {
    detail = "staging directory identity or private permissions changed";
  } else {
    file = ::openat(parent, filename.c_str(), flags);
    if (file < 0)
      detail = "could not open staged output: " + std::string(std::strerror(errno));
  }
  const bool closed = ::close(parent) == 0;
  if (!closed) {
    const int error = errno;
    if (!detail.empty())
      detail += "; ";
    detail += "could not close staging directory: " + std::string(std::strerror(error));
  }
  if (file < 0)
    return -1;
  struct stat output{};
  if (closed) {
    if (::fstat(file, &output) != 0) {
      detail = "could not inspect staged output: " + std::string(std::strerror(errno));
    } else if (!S_ISREG(output.st_mode) || output.st_uid != ::geteuid() || output.st_nlink != 1 ||
               (output.st_mode & (S_ISUID | S_ISGID | S_ISVTX)) != 0) {
      detail = "staged output is not a private regular file";
    } else if ((output.st_mode & (S_IWGRP | S_IWOTH)) == 0 ||
               ::fchmod(file, output.st_mode & 0755) == 0) {
      return file;
    } else {
      detail = "could not restrict writes to staged output: " + std::string(std::strerror(errno));
    }
  }
  if (::close(file) != 0)
    detail += "; could not close staged output: " + std::string(std::strerror(errno));
  return -1;
}
#endif

ExclusiveStagedFileWriter::~ExclusiveStagedFileWriter() {
  std::string detail;
  if (!close(detail))
    std::fprintf(stderr, "[NBL-CLI-FS-CLEANUP] %s\n", detail.c_str());
}

bool ExclusiveStagedFileWriter::create(const fs::path &path, std::string &detail,
                                       StagedFileKind kind) {
  if (is_open()) {
    detail = "staged writer already owns an open file";
    return false;
  }
  const auto *failure = kind == StagedFileKind::GeneratedSource
                          ? "failed to exclusively create generated source: "
                          : "failed to exclusively create staged file: ";
#if defined(_WIN32)
  HANDLE handle = ::CreateFileW(path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                                FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
  if (handle == INVALID_HANDLE_VALUE) {
    detail = failure + windows_error(::GetLastError());
    return false;
  }
  handle_ = handle;
  BY_HANDLE_FILE_INFORMATION info{};
  if (::GetFileInformationByHandle(handle, &info) == 0) {
    detail = "failed to inspect new staged file: " + windows_error(::GetLastError());
    return finish_failed_write(*this, detail);
  }
  if ((info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0U ||
      info.nNumberOfLinks != 1U) {
    detail = "new staged file is a directory, reparse point, or multiply linked file";
    return finish_failed_write(*this, detail);
  }
#else
#ifndef O_NOFOLLOW
  detail = "this POSIX host does not provide O_NOFOLLOW for staged files";
  return false;
#else
  int flags = O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW;
#ifdef O_CLOEXEC
  flags |= O_CLOEXEC;
#endif
  const mode_t mode = kind == StagedFileKind::GeneratedSource ? 0644 : 0600;
  descriptor_ = ::open(path.c_str(), flags, mode);
  if (descriptor_ < 0) {
    detail = failure + std::string(std::strerror(errno));
    return false;
  }
#endif
#endif
  detail.clear();
  return true;
}

bool ExclusiveStagedFileWriter::write(std::span<const char> bytes, std::string &detail) {
  if (!is_open()) {
    detail = "cannot write to a closed staged file";
    return false;
  }
  std::size_t offset = 0U;
  while (offset < bytes.size()) {
#if defined(_WIN32)
    const DWORD request = static_cast<DWORD>(
      std::min<std::size_t>(bytes.size() - offset, std::numeric_limits<DWORD>::max()));
    DWORD written = 0U;
    if (::WriteFile(handle_, bytes.data() + offset, request, &written, nullptr) == 0) {
      detail = "failed to write staged file: " + windows_error(::GetLastError());
      return false;
    }
#else
    const std::size_t request =
      std::min<std::size_t>(bytes.size() - offset, std::numeric_limits<int>::max());
    const ssize_t written = ::write(descriptor_, bytes.data() + offset, request);
    if (written < 0 && errno == EINTR)
      continue;
    if (written < 0) {
      detail = "failed to write staged file: " + std::string(std::strerror(errno));
      return false;
    }
#endif
    if (written == 0) {
      detail = "staged file write made no progress";
      return false;
    }
    offset += static_cast<std::size_t>(written);
  }
  detail.clear();
  return true;
}

bool ExclusiveStagedFileWriter::close(std::string &detail) noexcept {
#if defined(_WIN32)
  if (handle_ == nullptr) {
    detail.clear();
    return true;
  }
  HANDLE handle = handle_;
  handle_ = nullptr;
  if (::CloseHandle(handle) == 0) {
    detail = "failed to close staged file: " + windows_error(::GetLastError());
    return false;
  }
#else
  if (descriptor_ < 0) {
    detail.clear();
    return true;
  }
  const int descriptor = descriptor_;
  descriptor_ = -1;
  if (::close(descriptor) != 0) {
    detail = "failed to close staged file: " + std::string(std::strerror(errno));
    return false;
  }
#endif
  detail.clear();
  return true;
}

bool write_new_regular_file(const fs::path &path, std::string_view contents, std::string &detail,
                            StagedFileKind kind) {
  ExclusiveStagedFileWriter output;
  if (!output.create(path, detail, kind))
    return false;
  if (!output.write(std::span<const char>(contents), detail))
    return finish_failed_write(output, detail);
  return output.close(detail);
}

} // namespace nebula::cli
