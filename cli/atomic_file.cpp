#include "cli/atomic_file.hpp"

#include "cli/artifact_digest.hpp"
#include "cli/move_no_replace.hpp"

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstring>
#include <limits>
#include <optional>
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

bool same_contents(const StableFilePrefix &file, std::string_view text) {
  return file.file_size == text.size() && file.bytes.size() == text.size() &&
         (text.empty() || std::memcmp(file.bytes.data(), text.data(), text.size()) == 0);
}

bool still_matches(const std::filesystem::path &path, std::string_view expected,
                   std::string &detail) {
  const auto current = read_stable_file_prefix(path, expected.size(), kMaxReusableArtifactBytes);
  if (!current.ok()) {
    detail = "could not recheck the original file: " + current.detail;
    return false;
  }
  if (!same_contents(*current.value, expected)) {
    detail = "file contents changed since they were read";
    return false;
  }
  return true;
}

enum class Install { Create, Replace, Preserve };

bool publish(const std::filesystem::path &path, std::string_view payload,
             Install mode, std::string &detail,
             std::optional<std::string_view> expected = std::nullopt) {
  const bool preserve_existing = mode == Install::Preserve;
#if defined(_WIN32)
  const auto windows_error_message = [](DWORD error) {
    return std::system_category().message(static_cast<int>(error));
  };
  const auto append_windows_cleanup_error = [&](std::string_view operation, DWORD error) {
    if (!detail.empty())
      detail += "; ";
    detail += std::string(operation) + ": " + windows_error_message(error);
  };
  if (preserve_existing) {
    // ReplaceFileW needs delete sharing on the original. Reject a known
    // conflict before creating any staging or backup names. The final
    // snapshot check and ReplaceFileW still have to detect later changes.
    const HANDLE original = ::CreateFileW(
        path.c_str(), GENERIC_READ | DELETE | SYNCHRONIZE,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING,
        FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (original == INVALID_HANDLE_VALUE) {
      detail = "cannot open original for replacement: " + windows_error_message(::GetLastError());
      return false;
    }
    if (!::CloseHandle(original)) {
      detail = "failed to close original before staging: " + windows_error_message(::GetLastError());
      return false;
    }
  }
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
  bool installed = false;
  if (complete && preserve_existing) {
    // ReplaceFileW preserves the destination's attributes and ACL. Without an
    // explicit backup, ERROR_UNABLE_TO_MOVE_REPLACEMENT can lose the original.
    // Reserve a fresh directory so the backup cannot overwrite a sibling.
    auto directory = temporary_path;
    directory += L".d";
    const auto backup = directory / L"old";
    if (!::CreateDirectoryW(directory.c_str(), nullptr)) {
      detail = "could not reserve file backup: " + windows_error_message(::GetLastError());
      complete = false;
    } else {
      if (expected)
        complete = still_matches(path, *expected, detail);
      if (complete) {
        installed = ::ReplaceFileW(path.c_str(), temporary_path.c_str(), backup.c_str(),
                                   0, nullptr, nullptr) != 0;
        if (!installed) {
          const DWORD error = ::GetLastError();
          detail = "file publication failed: " + windows_error_message(error);
          complete = false;
          // In this specific state Windows has moved the original to backup.
          // Never overwrite another writer's file during recovery.
          if (error == ERROR_UNABLE_TO_MOVE_REPLACEMENT_2 &&
              !::MoveFileExW(backup.c_str(), path.c_str(), MOVEFILE_WRITE_THROUGH)) {
            append_windows_cleanup_error("original file restoration failed", ::GetLastError());
            detail += "; inspect backup at " + backup.string();
          }
        } else if (!::DeleteFileW(backup.c_str())) {
          const DWORD error = ::GetLastError();
          detail = "replacement installed but could not remove backup " + backup.string() +
                   ": " + windows_error_message(error);
          return false;
        }
      }
      if (!::RemoveDirectoryW(directory.c_str())) {
        const DWORD error = ::GetLastError();
        if (installed)
          detail = "replacement installed";
        append_windows_cleanup_error("file backup directory cleanup failed", error);
        detail += " (" + directory.string() + ")";
        complete = false;
      }
    }
  } else if (complete && mode == Install::Create) {
    complete = move_no_replace(temporary_path, path, detail);
  } else if (complete && !::MoveFileExW(temporary_path.c_str(), path.c_str(),
                                        MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
    detail = "file publication failed: " + windows_error_message(::GetLastError());
    complete = false;
  }
  if (!complete && !installed) {
    if (::DeleteFileW(temporary_path.c_str()) == 0) {
      const DWORD cleanup_error = ::GetLastError();
      if (cleanup_error != ERROR_FILE_NOT_FOUND)
        append_windows_cleanup_error("file staging cleanup failed", cleanup_error);
    }
  }
  return complete;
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
  if (complete && expected)
    complete = still_matches(path, *expected, detail);
  if (complete && mode == Install::Create) {
    complete = move_no_replace(temporary_path.data(), path, detail);
  } else if (complete && ::rename(temporary_path.data(), path.c_str()) != 0) {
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

bool create_file_atomically(const std::filesystem::path &path, std::string_view payload,
                            std::string &detail) {
  detail.clear();
  return publish(path, payload, Install::Create, detail);
}

bool replace_file_atomically(const std::filesystem::path &path, std::string_view payload,
                             std::string &detail) {
  detail.clear();
  return publish(path, payload, Install::Replace, detail);
}

bool replace_matching_file_atomically(const std::filesystem::path &path, std::string_view expected,
                                      std::string_view payload, std::string &detail) {
  detail.clear();
  return publish(path, payload, Install::Preserve, detail, expected);
}

FileUpdate update_file_atomically(const std::filesystem::path &path, std::string_view payload,
                                  std::string &detail) {
  detail.clear();
  const auto prior = read_stable_file_prefix(path, payload.size(), kMaxReusableArtifactBytes);
  if (!prior.ok() && prior.error != FileDigestErrorCode::Missing) {
    detail = prior.detail;
    return FileUpdate::Failed;
  }
  if (prior.ok() && same_contents(*prior.value, payload))
    return FileUpdate::Unchanged;

  const auto mode = prior.ok() ? Install::Preserve : Install::Replace;
  return publish(path, payload, mode, detail) ? FileUpdate::Written : FileUpdate::Failed;
}

} // namespace nebula::cli
