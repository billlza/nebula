#pragma once

#include <cerrno>
#include <cstring>
#include <filesystem>
#include <string>
#include <system_error>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <fcntl.h>
#include <unistd.h>
#if defined(__linux__)
#include <sys/syscall.h>
#elif defined(__APPLE__)
#include <stdio.h>
#endif
#endif

namespace nebula::cli {

// Commit a staged file only if its destination is still absent. Testing the
// destination before a replacing rename would race a concurrent creator.
[[nodiscard]] inline bool move_no_replace(const std::filesystem::path &source,
                                          const std::filesystem::path &destination,
                                          std::string &detail) {
#if defined(_WIN32)
  if (::MoveFileExW(source.c_str(), destination.c_str(), MOVEFILE_WRITE_THROUGH) == 0) {
    detail = "no-replace move failed: " +
             std::system_category().message(static_cast<int>(::GetLastError()));
    return false;
  }
#elif defined(__linux__)
  constexpr unsigned kRenameNoReplace = 1U;
  long result;
  do {
    result = ::syscall(SYS_renameat2, AT_FDCWD, source.c_str(), AT_FDCWD, destination.c_str(),
                       kRenameNoReplace);
  } while (result != 0 && errno == EINTR);
  if (result != 0) {
    detail = "atomic no-replace move failed: " + std::string(std::strerror(errno));
    return false;
  }
#elif defined(__APPLE__)
  int result;
  do {
    result = ::renameatx_np(AT_FDCWD, source.c_str(), AT_FDCWD, destination.c_str(), RENAME_EXCL);
  } while (result != 0 && errno == EINTR);
  if (result != 0) {
    detail = "atomic no-replace move failed: " + std::string(std::strerror(errno));
    return false;
  }
#else
  (void)source;
  (void)destination;
  detail = "this host does not provide an atomic no-replace rename primitive";
  return false;
#endif
  return true;
}

} // namespace nebula::cli
