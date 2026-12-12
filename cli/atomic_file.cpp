#include "atomic_file.hpp"

#include "artifact_digest.hpp"

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstring>
#include <limits>
#include <system_error>
#include <vector>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <cstdlib>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace nebula::cli {
namespace {

bool publish(const std::filesystem::path &path, std::string_view payload,
             bool preserve_existing, std::string &detail) {
#if defined(_WIN32)
  const auto windows_error_message = [](DWORD error) {
    return std::system_category().message(static_cast<int>(error));
  };
  const auto append_windows_cleanup_error = [&](std::string_view operation, DWORD error) {
    if (!detail.empty())
      detail += "; ";
    detail += std::string(operation) + ": " + windows_error_message(error);
  };
  HANDLE descriptor = INVALID_HANDLE_VALUE;
  std::filesystem::path temporary_path;
  DWORD temporary_create_error = ERROR_SUCCESS;
  for (std::size_t attempt = 0U; attempt < 64U; ++attempt) {
    const auto tick = std::chrono::steady_clock::now().time_since_epoch().count();
    const std::wstring temporary_name =
      path.filename().wstring() + L".tmp." +
      std::to_wstring(static_cast<unsigned long>(::GetCurrentProcessId())) + L"." +
      std::to_wstring(tick) + L"." + std::to_wstring(attempt);
    temporary_path = path.parent_path() / temporary_name;
    descriptor = ::CreateFileW(temporary_path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                               FILE_ATTRIBUTE_NORMAL | FILE_FLAG_WRITE_THROUGH, nullptr);
    if (descriptor != INVALID_HANDLE_VALUE)
      break;
    temporary_create_error = ::GetLastError();
    if (temporary_create_error != ERROR_FILE_EXISTS &&
        temporary_create_error != ERROR_ALREADY_EXISTS) {
      detail = "failed to create an exclusive staging file: " +
               windows_error_message(temporary_create_error);
      return false;
    }
  }
  if (descriptor == INVALID_HANDLE_VALUE) {
    detail = "failed to allocate a unique staging file after 64 attempts: " +
             windows_error_message(temporary_create_error);
    return false;
  }

  bool complete = true;
  std::size_t written = 0U;
  while (written < payload.size()) {
    const std::size_t remaining = payload.size() - written;
    const DWORD requested = static_cast<DWORD>(
      std::min(remaining, static_cast<std::size_t>(std::numeric_limits<DWORD>::max())));
    DWORD count = 0U;
    if (::WriteFile(descriptor, payload.data() + written, requested, &count, nullptr) == 0) {
      detail = "file write failed: " + windows_error_message(::GetLastError());
      complete = false;
      break;
    }
    if (count == 0U) {
      detail = "file write made no progress";
      complete = false;
      break;
    }
    written += static_cast<std::size_t>(count);
  }
  if (complete && ::FlushFileBuffers(descriptor) == 0) {
    detail = "file flush failed: " + windows_error_message(::GetLastError());
    complete = false;
  }
  if (::CloseHandle(descriptor) == 0) {
    append_windows_cleanup_error("file close failed", ::GetLastError());
    complete = false;
  }
  if (complete) {
    // ReplaceFile preserves the destination security descriptor and attributes.
    const BOOL published = preserve_existing
      ? ::ReplaceFileW(path.c_str(), temporary_path.c_str(), nullptr, 0, nullptr, nullptr)
      : ::MoveFileExW(temporary_path.c_str(), path.c_str(),
                      MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH);
    if (published == 0) {
      detail = "file publication failed: " + windows_error_message(::GetLastError());
      complete = false;
    }
  }
  if (!complete) {
    if (::DeleteFileW(temporary_path.c_str()) == 0) {
      const DWORD cleanup_error = ::GetLastError();
      if (cleanup_error != ERROR_FILE_NOT_FOUND)
        append_windows_cleanup_error("file staging cleanup failed", cleanup_error);
    }
    return false;
  }
  return true;
#else
  struct stat previous {};
  if (preserve_existing) {
    if (::lstat(path.c_str(), &previous) != 0 || ::access(path.c_str(), W_OK) != 0) {
      detail = "cannot update existing file: " + std::string(std::strerror(errno));
      return false;
    }
    if (!S_ISREG(previous.st_mode) || previous.st_uid != ::geteuid()) {
      detail = "replacement requires a regular file owned by the current user";
      return false;
    }
  }
  std::string temporary_template = path.string() + ".tmp.XXXXXX";
  std::vector<char> temporary_path(temporary_template.begin(), temporary_template.end());
  temporary_path.push_back('\0');
  const int descriptor = ::mkstemp(temporary_path.data());
  if (descriptor < 0) {
    detail =
      "failed to create an exclusive staging file: " + std::string(std::strerror(errno));
    return false;
  }

  bool complete = true;
  std::size_t written = 0U;
  while (written < payload.size()) {
    const ssize_t count = ::write(descriptor, payload.data() + written, payload.size() - written);
    if (count < 0 && errno == EINTR)
      continue;
    if (count <= 0) {
      detail = count == 0 ? "file write made no progress"
                          : "file write failed: " + std::string(std::strerror(errno));
      complete = false;
      break;
    }
    written += static_cast<std::size_t>(count);
  }
  // Restore only the ordinary access bits of the existing project file on
  // the new staging inode. Never change permissions on the original.
  if (complete && preserve_existing && ::fchmod(descriptor, previous.st_mode & 0777U) != 0) {
    detail = "could not preserve file mode: " + std::string(std::strerror(errno));
    complete = false;
  }
  while (complete && ::fsync(descriptor) != 0) {
    if (errno == EINTR)
      continue;
    detail = "file flush failed: " + std::string(std::strerror(errno));
    complete = false;
  }
  if (::close(descriptor) != 0) {
    const int close_error = errno;
    if (!detail.empty())
      detail += "; ";
    detail += "file close failed: " + std::string(std::strerror(close_error));
    complete = false;
  }
  if (complete && ::rename(temporary_path.data(), path.c_str()) != 0) {
    detail = "file publication failed: " + std::string(std::strerror(errno));
    complete = false;
  }
  if (!complete) {
    if (::unlink(temporary_path.data()) != 0 && errno != ENOENT) {
      const int cleanup_error = errno;
      if (!detail.empty())
        detail += "; ";
      detail += "file staging cleanup failed: " + std::string(std::strerror(cleanup_error));
    }
    return false;
  }
  return true;
#endif
}

} // namespace

bool replace_file_atomically(const std::filesystem::path &path, std::string_view payload,
                             std::string &detail) {
  detail.clear();
  return publish(path, payload, false, detail);
}

FileUpdate update_file_atomically(const std::filesystem::path &path, std::string_view payload,
                                  std::string &detail) {
  detail.clear();
  const auto prior = read_stable_file_prefix(path, payload.size(), kMaxReusableArtifactBytes);
  if (!prior.ok() && prior.error != FileDigestErrorCode::Missing) {
    detail = prior.detail;
    return FileUpdate::Failed;
  }
  if (prior.ok() && prior.value->file_size == payload.size() &&
      (payload.empty() || std::memcmp(prior.value->bytes.data(), payload.data(), payload.size()) == 0))
    return FileUpdate::Unchanged;

  return publish(path, payload, prior.ok(), detail) ? FileUpdate::Written : FileUpdate::Failed;
}

} // namespace nebula::cli
