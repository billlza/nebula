#include "cli/local_registry_filesystem_internal.hpp"

#if defined(_WIN32)
#include "cli/windows_private_security.hpp"
#endif

#include <cerrno>
#include <cstring>
#include <system_error>
#include <utility>

#if !defined(_WIN32)
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace nebula::cli::local_registry_internal {
namespace {

namespace fs = std::filesystem;

bool is_missing_status(const fs::file_status &status, const std::error_code &error) {
  return status.type() == fs::file_type::not_found || error == std::errc::no_such_file_or_directory;
}

} // namespace

LocalRegistryTransactionError make_error(LocalRegistryTransactionErrorCode code,
                                         std::string operation, fs::path path, std::string detail) {
  return {code, std::move(operation), std::move(path), std::move(detail)};
}

void append_detail(std::string &detail, std::string_view addition) {
  if (!detail.empty())
    detail += "; ";
  detail += addition;
}

#if defined(_WIN32)
std::string windows_error(unsigned long error) {
  return std::system_category().message(static_cast<int>(error));
}

bool path_is_reparse_point(const fs::path &path, std::string &detail) {
  const DWORD attributes = ::GetFileAttributesW(path.c_str());
  if (attributes == INVALID_FILE_ATTRIBUTES) {
    detail = "failed to inspect Windows path attributes: " + windows_error(::GetLastError());
    return true;
  }
  if ((attributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0U) {
    detail = "path is a Windows reparse point";
    return true;
  }
  detail.clear();
  return false;
}
#endif

bool inspect_plain_directory(const fs::path &path, bool allow_missing, std::string &detail) {
  std::error_code error;
  const fs::file_status status = fs::symlink_status(path, error);
  if (is_missing_status(status, error)) {
    if (allow_missing) {
      detail.clear();
      return true;
    }
    detail = "directory does not exist";
    return false;
  }
  if (error) {
    detail = "failed to inspect directory: " + error.message();
    return false;
  }
  if (fs::is_symlink(status) || !fs::is_directory(status)) {
    detail = fs::is_symlink(status) ? "directory is a symbolic link" : "path is not a directory";
    return false;
  }
#if defined(_WIN32)
  if (path_is_reparse_point(path, detail))
    return false;
#endif
  detail.clear();
  return true;
}

bool ensure_plain_directory(const fs::path &path, std::string &detail) {
  if (!inspect_plain_directory(path, true, detail))
    return false;
  std::error_code status_error;
  const fs::file_status status = fs::symlink_status(path, status_error);
  if (!is_missing_status(status, status_error))
    return !status_error && inspect_plain_directory(path, false, detail);
  std::error_code create_error;
  fs::create_directories(path, create_error);
  if (create_error) {
    detail = "failed to create directory: " + create_error.message();
    return false;
  }
  return inspect_plain_directory(path, false, detail);
}

bool inspect_relative_path(const fs::path &path, const LocalRegistryTreeLimits &limits,
                           std::string &detail) {
  if (path.empty() || path.is_absolute() || path.has_root_path()) {
    detail = "registry entry path must be non-empty and relative";
    return false;
  }
  const fs::path normalized = path.lexically_normal();
  if (normalized != path || normalized == ".") {
    detail = "registry entry path must already be lexically normalized";
    return false;
  }
  for (const fs::path &component : normalized) {
    if (component.empty() || component == "." || component == "..") {
      detail = "registry entry path contains an unsafe component";
      return false;
    }
  }
  const std::string encoded = normalized.generic_string();
  if (encoded.size() > limits.max_relative_path_bytes) {
    detail = "registry entry path exceeds " + std::to_string(limits.max_relative_path_bytes) +
             " encoded bytes";
    return false;
  }
  if (encoded.find('\0') != std::string::npos) {
    detail = "registry entry path contains a NUL byte";
    return false;
  }
  detail.clear();
  return true;
}

bool cleanup_tree(const fs::path &path, std::string &detail) {
  if (path.empty()) {
    detail.clear();
    return true;
  }
  std::error_code status_error;
  const fs::file_status status = fs::symlink_status(path, status_error);
  if (is_missing_status(status, status_error)) {
    detail.clear();
    return true;
  }
  if (status_error) {
    detail = "failed to inspect cleanup path: " + status_error.message();
    return false;
  }
  if (fs::is_symlink(status) || !fs::is_directory(status)) {
    detail = "cleanup path is no longer the transaction directory";
    return false;
  }
#if defined(_WIN32)
  if (path_is_reparse_point(path, detail))
    return false;
#endif
  std::error_code remove_error;
  fs::remove_all(path, remove_error);
  if (remove_error) {
    detail = "failed to remove transaction directory: " + remove_error.message();
    return false;
  }
  detail.clear();
  return true;
}

#if defined(_WIN32)
namespace {

bool validate_private_directory_handle(HANDLE handle, std::string &detail) {
  BY_HANDLE_FILE_INFORMATION info{};
  bool valid = ::GetFileInformationByHandle(handle, &info) != 0 &&
               (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0U &&
               (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) == 0U;
  if (valid) {
    valid =
      validate_windows_private_object_security(handle, WindowsPrivateObjectKind::Directory, detail);
  }
  if (::CloseHandle(handle) == 0) {
    append_detail(detail,
                  "failed to close private directory handle: " + windows_error(::GetLastError()));
    valid = false;
  }
  if (!valid && detail.empty())
    detail = "private directory is a reparse point or has an unsafe type";
  return valid;
}

} // namespace

bool create_private_directory(const fs::path &path, bool &already_exists, std::string &detail) {
  already_exists = false;
  WindowsPrivateSecurityDescriptor security;
  if (!prepare_windows_private_security(WindowsPrivateObjectKind::Directory, security, detail))
    return false;
  const BOOL created = ::CreateDirectoryW(path.c_str(), security.attributes());
  const DWORD create_error = created != 0 ? ERROR_SUCCESS : ::GetLastError();
  if (!security.release(detail)) {
    if (created != 0) {
      std::error_code remove_error;
      fs::remove(path, remove_error);
      if (remove_error) {
        append_detail(detail, "failed to remove directory after security-descriptor cleanup: " +
                                remove_error.message());
      }
    }
    return false;
  }
  if (created == 0) {
    if (create_error == ERROR_ALREADY_EXISTS) {
      already_exists = true;
      detail.clear();
      return true;
    }
    detail = "failed to create private directory: " + windows_error(create_error);
    return false;
  }
  HANDLE handle = ::CreateFileW(path.c_str(), FILE_READ_ATTRIBUTES | READ_CONTROL,
                                FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING,
                                FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
  if (handle == INVALID_HANDLE_VALUE) {
    detail = "failed to bind new private directory: " + windows_error(::GetLastError());
    std::error_code remove_error;
    fs::remove(path, remove_error);
    if (remove_error)
      append_detail(detail,
                    "failed to remove unbound private directory: " + remove_error.message());
    return false;
  }
  if (validate_private_directory_handle(handle, detail))
    return true;
  std::error_code remove_error;
  fs::remove(path, remove_error);
  if (remove_error)
    append_detail(detail, "failed to remove invalid private directory: " + remove_error.message());
  return false;
}

bool validate_existing_private_directory(const fs::path &path, std::string &detail) {
  HANDLE handle = ::CreateFileW(path.c_str(), FILE_READ_ATTRIBUTES | READ_CONTROL,
                                FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING,
                                FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
  if (handle == INVALID_HANDLE_VALUE) {
    detail = "failed to open private directory: " + windows_error(::GetLastError());
    return false;
  }
  return validate_private_directory_handle(handle, detail);
}
#else
bool create_private_directory(const fs::path &path, bool &already_exists, std::string &detail) {
  already_exists = false;
  if (::mkdir(path.c_str(), S_IRWXU) != 0) {
    if (errno == EEXIST) {
      already_exists = true;
      detail.clear();
      return true;
    }
    detail = "failed to create private directory: " + std::string(std::strerror(errno));
    return false;
  }
  detail.clear();
  return true;
}

bool validate_existing_private_directory(const fs::path &path, std::string &detail) {
  struct stat status{};
  if (::lstat(path.c_str(), &status) != 0) {
    detail = "failed to inspect private directory: " + std::string(std::strerror(errno));
    return false;
  }
  if (!S_ISDIR(status.st_mode) || status.st_uid != ::geteuid() ||
      (status.st_mode & (S_IRWXG | S_IRWXO)) != 0) {
    detail = !S_ISDIR(status.st_mode)       ? "private directory path is not a plain directory"
             : status.st_uid != ::geteuid() ? "private directory is not owned by the effective user"
                                            : "private directory grants group or other access";
    return false;
  }
  detail.clear();
  return true;
}
#endif

bool ensure_private_directory(const fs::path &path, std::string &detail) {
  bool already_exists = false;
  if (!create_private_directory(path, already_exists, detail))
    return false;
  if (validate_existing_private_directory(path, detail))
    return true;
  if (!already_exists) {
    std::error_code remove_error;
    fs::remove(path, remove_error);
    if (remove_error)
      append_detail(detail,
                    "failed to remove invalid private directory: " + remove_error.message());
  }
  return false;
}

} // namespace nebula::cli::local_registry_internal
