#include "cli/local_registry_lock.hpp"

#include "cli/local_registry_filesystem_internal.hpp"

#if defined(_WIN32)
#include "cli/windows_private_security.hpp"
#endif

#include <cerrno>
#include <cstdio>
#include <cstring>
#include <string>
#include <utility>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace nebula::cli {
namespace {

namespace fs = std::filesystem;
namespace registry_fs = local_registry_internal;

LocalRegistryPackageLockBeginResult fail(LocalRegistryTransactionErrorCode code,
                                         std::string operation, fs::path path, std::string detail) {
  LocalRegistryPackageLockBeginResult result;
  result.error =
    registry_fs::make_error(code, std::move(operation), std::move(path), std::move(detail));
  return result;
}

#if defined(_WIN32)
bool close_candidate_lock(HANDLE handle, std::string &detail) {
  if (::CloseHandle(handle) != 0)
    return true;
  registry_fs::append_detail(detail, "failed to close candidate registry lock: " +
                                       registry_fs::windows_error(::GetLastError()));
  return false;
}
#else
bool close_candidate_lock(int descriptor, std::string &detail) {
  if (::close(descriptor) == 0)
    return true;
  registry_fs::append_detail(detail, "failed to close candidate registry lock: " +
                                       std::string(std::strerror(errno)));
  return false;
}
#endif

} // namespace

struct LocalRegistryPackageLock::Impl {
#if defined(_WIN32)
  HANDLE handle = INVALID_HANDLE_VALUE;
  OVERLAPPED range{};
#else
  int descriptor = -1;
#endif
  fs::path path;
};

LocalRegistryPackageLock::LocalRegistryPackageLock(std::unique_ptr<Impl> implementation)
    : impl_(std::move(implementation)) {}

LocalRegistryPackageLock::~LocalRegistryPackageLock() {
  const LocalRegistryTransactionError error = release();
  if (error.code != LocalRegistryTransactionErrorCode::None) {
    std::fprintf(stderr, "[NBL-CLI-REGISTRY-CLEANUP] %s: %s\n", error.operation.c_str(),
                 error.detail.c_str());
  }
}

LocalRegistryTransactionError LocalRegistryPackageLock::release() noexcept {
  if (impl_ == nullptr)
    return {};
  std::string detail;
#if defined(_WIN32)
  if (impl_->handle != INVALID_HANDLE_VALUE) {
    if (::UnlockFileEx(impl_->handle, 0, MAXDWORD, MAXDWORD, &impl_->range) == 0) {
      detail =
        "failed to unlock package registry lock: " + registry_fs::windows_error(::GetLastError());
    }
    if (::CloseHandle(impl_->handle) == 0) {
      registry_fs::append_detail(detail, "failed to close package registry lock: " +
                                           registry_fs::windows_error(::GetLastError()));
    }
    impl_->handle = INVALID_HANDLE_VALUE;
  }
#else
  if (impl_->descriptor >= 0) {
    int unlock_result = 0;
    do {
      unlock_result = ::flock(impl_->descriptor, LOCK_UN);
    } while (unlock_result != 0 && errno == EINTR);
    if (unlock_result != 0) {
      detail = "failed to unlock package registry lock: " + std::string(std::strerror(errno));
    }
    if (::close(impl_->descriptor) != 0) {
      registry_fs::append_detail(detail, "failed to close package registry lock: " +
                                           std::string(std::strerror(errno)));
    }
    impl_->descriptor = -1;
  }
#endif
  const fs::path path = impl_->path;
  impl_.reset();
  return detail.empty()
           ? LocalRegistryTransactionError{}
           : registry_fs::make_error(LocalRegistryTransactionErrorCode::CleanupIncomplete,
                                     "release package lock", path, std::move(detail));
}

LocalRegistryPackageLockBeginResult acquire_package_lock(const fs::path &registry_root,
                                                         const PackageIdentity &identity,
                                                         bool exclusive) {
  if (registry_root.empty() || !registry_root.is_absolute()) {
    return fail(LocalRegistryTransactionErrorCode::InvalidPlan, "validate registry root",
                registry_root, "registry root must be an absolute path");
  }
  std::string detail;
  if (!registry_fs::ensure_plain_directory(registry_root, detail)) {
    return fail(LocalRegistryTransactionErrorCode::UnsafePath, "prepare registry root",
                registry_root, std::move(detail));
  }
  const fs::path lock_root = registry_root / ".nebula-publish-locks";
  const fs::path package_lock_root = lock_root / identity.name();
  if (!registry_fs::ensure_private_directory(lock_root, detail) ||
      !registry_fs::ensure_private_directory(package_lock_root, detail)) {
    return fail(LocalRegistryTransactionErrorCode::UnsafePath,
                "prepare package registry lock directory", package_lock_root, std::move(detail));
  }
  const fs::path lock_path = package_lock_root / (identity.version() + ".lock");
  auto implementation = std::make_unique<LocalRegistryPackageLock::Impl>();
  implementation->path = lock_path;

#if defined(_WIN32)
  if (!validate_windows_persistent_acl_support(package_lock_root, detail)) {
    return fail(LocalRegistryTransactionErrorCode::UnsafePath, "validate registry lock volume",
                package_lock_root, std::move(detail));
  }
  WindowsPrivateSecurityDescriptor security;
  if (!prepare_windows_private_security(WindowsPrivateObjectKind::File, security, detail)) {
    return fail(LocalRegistryTransactionErrorCode::Io, "prepare package registry lock", lock_path,
                std::move(detail));
  }
  HANDLE handle =
    ::CreateFileW(lock_path.c_str(), GENERIC_READ | GENERIC_WRITE | READ_CONTROL,
                  FILE_SHARE_READ | FILE_SHARE_WRITE, security.attributes(), CREATE_NEW,
                  FILE_ATTRIBUTE_HIDDEN | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
  const DWORD create_error = handle == INVALID_HANDLE_VALUE ? ::GetLastError() : ERROR_SUCCESS;
  if (!security.release(detail)) {
    if (handle != INVALID_HANDLE_VALUE)
      (void)close_candidate_lock(handle, detail);
    return fail(LocalRegistryTransactionErrorCode::CleanupIncomplete,
                "release registry lock security descriptor", lock_path, std::move(detail));
  }
  if (handle == INVALID_HANDLE_VALUE &&
      (create_error == ERROR_FILE_EXISTS || create_error == ERROR_ALREADY_EXISTS)) {
    handle = ::CreateFileW(lock_path.c_str(), GENERIC_READ | GENERIC_WRITE | READ_CONTROL,
                           FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING,
                           FILE_ATTRIBUTE_HIDDEN | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
  }
  if (handle == INVALID_HANDLE_VALUE) {
    return fail(LocalRegistryTransactionErrorCode::Io, "open package registry lock", lock_path,
                registry_fs::windows_error(::GetLastError()));
  }
  BY_HANDLE_FILE_INFORMATION info{};
  if (::GetFileInformationByHandle(handle, &info) == 0 ||
      (info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0U ||
      info.nNumberOfLinks != 1U ||
      !validate_windows_private_object_security(handle, WindowsPrivateObjectKind::File, detail)) {
    if (detail.empty())
      detail = "registry lock is a directory, reparse point, or multiply linked file";
    const bool closed = close_candidate_lock(handle, detail);
    return fail(closed ? LocalRegistryTransactionErrorCode::UnsafePath
                       : LocalRegistryTransactionErrorCode::CleanupIncomplete,
                "inspect package registry lock", lock_path, std::move(detail));
  }
  OVERLAPPED range{};
  const DWORD lock_flags = LOCKFILE_FAIL_IMMEDIATELY | (exclusive ? LOCKFILE_EXCLUSIVE_LOCK : 0U);
  if (::LockFileEx(handle, lock_flags, 0, MAXDWORD, MAXDWORD, &range) == 0) {
    const DWORD lock_error = ::GetLastError();
    detail = registry_fs::windows_error(lock_error);
    const bool closed = close_candidate_lock(handle, detail);
    return fail(!closed ? LocalRegistryTransactionErrorCode::CleanupIncomplete
                : lock_error == ERROR_LOCK_VIOLATION ? LocalRegistryTransactionErrorCode::Busy
                                                     : LocalRegistryTransactionErrorCode::Io,
                "acquire package registry lock", lock_path, std::move(detail));
  }
  implementation->handle = handle;
  implementation->range = range;
#else
#ifndef O_NOFOLLOW
  return fail(LocalRegistryTransactionErrorCode::UnsafePath, "open package registry lock",
              lock_path, "this POSIX host does not provide O_NOFOLLOW");
#else
  const int descriptor =
    ::open(lock_path.c_str(), O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, S_IRUSR | S_IWUSR);
  if (descriptor < 0) {
    const int open_error = errno;
    return fail((open_error == ELOOP || open_error == EACCES || open_error == EPERM)
                  ? LocalRegistryTransactionErrorCode::UnsafePath
                  : LocalRegistryTransactionErrorCode::Io,
                "open package registry lock", lock_path, std::strerror(open_error));
  }
  errno = 0;
  struct stat status{};
  if (::fstat(descriptor, &status) != 0 || !S_ISREG(status.st_mode) ||
      status.st_uid != ::geteuid() || status.st_nlink != 1 ||
      (status.st_mode & (S_IRWXG | S_IRWXO)) != 0) {
    detail =
      errno == 0
        ? "registry lock must be a private, single-link regular file owned by the effective user"
        : "failed to inspect registry lock: " + std::string(std::strerror(errno));
    const bool closed = close_candidate_lock(descriptor, detail);
    return fail(closed ? LocalRegistryTransactionErrorCode::UnsafePath
                       : LocalRegistryTransactionErrorCode::CleanupIncomplete,
                "inspect package registry lock", lock_path, std::move(detail));
  }
  if (::flock(descriptor, (exclusive ? LOCK_EX : LOCK_SH) | LOCK_NB) != 0) {
    const int lock_error = errno;
    detail = std::strerror(lock_error);
    const bool closed = close_candidate_lock(descriptor, detail);
    return fail(!closed ? LocalRegistryTransactionErrorCode::CleanupIncomplete
                : (lock_error == EWOULDBLOCK || lock_error == EAGAIN)
                  ? LocalRegistryTransactionErrorCode::Busy
                  : LocalRegistryTransactionErrorCode::Io,
                "acquire package registry lock", lock_path, std::move(detail));
  }
  implementation->descriptor = descriptor;
#endif
#endif
  LocalRegistryPackageLockBeginResult result;
  result.lock = std::unique_ptr<LocalRegistryPackageLock>(
    new LocalRegistryPackageLock(std::move(implementation)));
  return result;
}

LocalRegistryPackageLockBeginResult
acquire_local_registry_package_lock(const fs::path &registry_root,
                                    const PackageIdentity &identity) {
  return acquire_package_lock(registry_root, identity, true);
}

LocalRegistryPackageLockBeginResult
acquire_local_registry_package_read_lease(const fs::path &registry_root,
                                          const PackageIdentity &identity) {
  return acquire_package_lock(registry_root, identity, false);
}

} // namespace nebula::cli
