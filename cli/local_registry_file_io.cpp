#include "local_registry_staged_file.hpp"

#include "local_registry_filesystem_internal.hpp"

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

#if !defined(_WIN32)
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace nebula::cli::local_registry_internal {
namespace {

namespace fs = std::filesystem;

bool finish_failed_write(ExclusiveStagedFileWriter &output, std::string &detail) {
  std::string close_detail;
  if (!output.close(close_detail))
    append_detail(detail, close_detail);
  return false;
}

} // namespace

ExclusiveStagedFileWriter::~ExclusiveStagedFileWriter() {
  std::string detail;
  if (!close(detail))
    std::fprintf(stderr, "[NBL-CLI-REGISTRY-CLEANUP] %s\n", detail.c_str());
}

bool ExclusiveStagedFileWriter::create(const fs::path &path, std::string &detail) {
#if defined(_WIN32)
  HANDLE handle = ::CreateFileW(path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                                FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
  if (handle == INVALID_HANDLE_VALUE) {
    detail = "failed to exclusively create staged file: " + windows_error(::GetLastError());
    return false;
  }
  handle_ = handle;
  BY_HANDLE_FILE_INFORMATION info{};
  if (::GetFileInformationByHandle(handle, &info) == 0 ||
      (info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0U ||
      info.nNumberOfLinks != 1U) {
    detail = "new staged file is a directory, reparse point, or multiply linked file";
    std::string close_detail;
    if (!close(close_detail))
      append_detail(detail, close_detail);
    return false;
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
  descriptor_ = ::open(path.c_str(), flags, S_IRUSR | S_IWUSR);
  if (descriptor_ < 0) {
    detail = "failed to exclusively create staged file: " + std::string(std::strerror(errno));
    return false;
  }
#endif
#endif
  detail.clear();
  return true;
}

bool ExclusiveStagedFileWriter::write(std::span<const char> bytes, std::string &detail) {
  std::size_t offset = 0U;
  while (offset < bytes.size()) {
#if defined(_WIN32)
    const DWORD request = static_cast<DWORD>(
      std::min<std::size_t>(bytes.size() - offset, std::numeric_limits<DWORD>::max()));
    DWORD written = 0U;
    if (::WriteFile(handle_, bytes.data() + offset, request, &written, nullptr) == 0 ||
        written == 0U) {
      detail = "failed to write staged file: " + windows_error(::GetLastError());
      return false;
    }
    offset += static_cast<std::size_t>(written);
#else
    const ssize_t written = ::write(descriptor_, bytes.data() + offset, bytes.size() - offset);
    if (written < 0 && errno == EINTR)
      continue;
    if (written <= 0) {
      detail = "failed to write staged file: " + std::string(std::strerror(errno));
      return false;
    }
    offset += static_cast<std::size_t>(written);
#endif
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

bool write_new_regular_file(const fs::path &path, std::span<const char> contents,
                            std::string &detail) {
  ExclusiveStagedFileWriter output;
  if (!output.create(path, detail))
    return false;
  if (!output.write(contents, detail))
    return finish_failed_write(output, detail);
  return output.close(detail);
}

} // namespace nebula::cli::local_registry_internal
