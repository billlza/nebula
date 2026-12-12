#include "local_registry_filesystem_internal.hpp"

#include "local_registry_staged_file.hpp"

#include <array>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <utility>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace nebula::cli::local_registry_internal {
namespace {

namespace fs = std::filesystem;

class BoundedSourceFile final {
public:
  BoundedSourceFile() = default;
  BoundedSourceFile(const BoundedSourceFile &) = delete;
  BoundedSourceFile &operator=(const BoundedSourceFile &) = delete;
  ~BoundedSourceFile() {
    std::string detail;
    if (!close(detail))
      std::fprintf(stderr, "[NBL-CLI-REGISTRY-CLEANUP] %s\n", detail.c_str());
  }

  [[nodiscard]] bool open(const fs::path &path, LocalRegistryTransactionErrorCode &code,
                          std::string &detail) {
#if defined(_WIN32)
    handle_ = ::CreateFileW(
      path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING,
      FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_SEQUENTIAL_SCAN, nullptr);
    if (handle_ == INVALID_HANDLE_VALUE) {
      const DWORD error = ::GetLastError();
      const DWORD attributes = ::GetFileAttributesW(path.c_str());
      if (attributes != INVALID_FILE_ATTRIBUTES &&
          (attributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0U) {
        code = LocalRegistryTransactionErrorCode::UnsafePath;
      } else if (error == ERROR_FILE_NOT_FOUND || error == ERROR_PATH_NOT_FOUND ||
                 error == ERROR_SHARING_VIOLATION || error == ERROR_LOCK_VIOLATION) {
        code = LocalRegistryTransactionErrorCode::ConcurrentModification;
      } else {
        code = LocalRegistryTransactionErrorCode::Io;
      }
      detail = "failed to open bounded package source: " + windows_error(error);
      return false;
    }
    FILE_ATTRIBUTE_TAG_INFO attributes{};
    if (::GetFileInformationByHandleEx(handle_, FileAttributeTagInfo, &attributes,
                                       sizeof(attributes)) == 0) {
      code = LocalRegistryTransactionErrorCode::Io;
      detail =
        "failed to inspect bounded package source attributes: " + windows_error(::GetLastError());
      return false;
    }
    if ((attributes.FileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0U) {
      code = LocalRegistryTransactionErrorCode::UnsafePath;
      detail = "bounded package source is a Windows reparse point";
      return false;
    }
    ::SetLastError(ERROR_SUCCESS);
    const DWORD file_type = ::GetFileType(handle_);
    const DWORD file_type_error = ::GetLastError();
    if (file_type == FILE_TYPE_UNKNOWN && file_type_error != ERROR_SUCCESS) {
      code = LocalRegistryTransactionErrorCode::Io;
      detail = "failed to inspect bounded package source type: " + windows_error(file_type_error);
      return false;
    }
    if (file_type != FILE_TYPE_DISK) {
      code = LocalRegistryTransactionErrorCode::UnsafePath;
      detail = "bounded package source is not a disk file";
      return false;
    }
    if (::GetFileInformationByHandle(handle_, &before_) == 0) {
      code = LocalRegistryTransactionErrorCode::Io;
      detail =
        "failed to inspect bounded package source identity: " + windows_error(::GetLastError());
      return false;
    }
    if ((before_.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) !=
        0U) {
      code = LocalRegistryTransactionErrorCode::UnsafePath;
      detail = "bounded package source is not a plain regular file";
      return false;
    }
#else
    int flags = O_RDONLY | O_NONBLOCK;
#ifdef O_CLOEXEC
    flags |= O_CLOEXEC;
#endif
#ifndef O_NOFOLLOW
    code = LocalRegistryTransactionErrorCode::UnsafePath;
    detail = "this POSIX host does not provide O_NOFOLLOW for package source copies";
    return false;
#else
    flags |= O_NOFOLLOW;
#endif
    descriptor_ = ::open(path.c_str(), flags);
    if (descriptor_ < 0) {
      const int error = errno;
      if (error == ENOENT || error == ENOTDIR) {
        code = LocalRegistryTransactionErrorCode::ConcurrentModification;
      } else if (error == ELOOP || error == ENXIO || error == EISDIR) {
        code = LocalRegistryTransactionErrorCode::UnsafePath;
      } else {
        code = LocalRegistryTransactionErrorCode::Io;
      }
      detail = "failed to open bounded package source: " + std::string(std::strerror(error));
      return false;
    }
    if (::fstat(descriptor_, &before_) != 0) {
      code = LocalRegistryTransactionErrorCode::Io;
      detail =
        "failed to inspect bounded package source identity: " + std::string(std::strerror(errno));
      return false;
    }
    if (!S_ISREG(before_.st_mode) || before_.st_size < 0) {
      code = LocalRegistryTransactionErrorCode::UnsafePath;
      detail = "bounded package source is not a plain regular file";
      return false;
    }
#endif
    code = LocalRegistryTransactionErrorCode::None;
    detail.clear();
    return true;
  }

  [[nodiscard]] std::uintmax_t size() const noexcept {
#if defined(_WIN32)
    return (static_cast<std::uint64_t>(before_.nFileSizeHigh) << 32U) | before_.nFileSizeLow;
#else
    return static_cast<std::uintmax_t>(before_.st_size);
#endif
  }

  [[nodiscard]] bool read(std::span<char> buffer, std::size_t &count, std::string &detail) {
    count = 0U;
#if defined(_WIN32)
    DWORD read_count = 0U;
    if (::ReadFile(handle_, buffer.data(), static_cast<DWORD>(buffer.size()), &read_count,
                   nullptr) == 0) {
      detail = "failed while reading bounded package source: " + windows_error(::GetLastError());
      return false;
    }
    count = static_cast<std::size_t>(read_count);
#else
    ssize_t read_count = 0;
    do {
      read_count = ::read(descriptor_, buffer.data(), buffer.size());
    } while (read_count < 0 && errno == EINTR);
    if (read_count < 0) {
      detail = "failed while reading bounded package source: " + std::string(std::strerror(errno));
      return false;
    }
    count = static_cast<std::size_t>(read_count);
#endif
    detail.clear();
    return true;
  }

  [[nodiscard]] bool unchanged(LocalRegistryTransactionErrorCode &code, std::string &detail) const {
#if defined(_WIN32)
    BY_HANDLE_FILE_INFORMATION after{};
    if (::GetFileInformationByHandle(handle_, &after) == 0) {
      code = LocalRegistryTransactionErrorCode::Io;
      detail =
        "failed to recheck bounded package source identity: " + windows_error(::GetLastError());
      return false;
    }
    const bool same =
      before_.dwVolumeSerialNumber == after.dwVolumeSerialNumber &&
      before_.nFileIndexHigh == after.nFileIndexHigh &&
      before_.nFileIndexLow == after.nFileIndexLow &&
      before_.nFileSizeHigh == after.nFileSizeHigh && before_.nFileSizeLow == after.nFileSizeLow &&
      before_.nNumberOfLinks == after.nNumberOfLinks &&
      before_.ftCreationTime.dwHighDateTime == after.ftCreationTime.dwHighDateTime &&
      before_.ftCreationTime.dwLowDateTime == after.ftCreationTime.dwLowDateTime &&
      before_.ftLastWriteTime.dwHighDateTime == after.ftLastWriteTime.dwHighDateTime &&
      before_.ftLastWriteTime.dwLowDateTime == after.ftLastWriteTime.dwLowDateTime &&
      before_.dwFileAttributes == after.dwFileAttributes;
#else
    struct stat after{};
    if (::fstat(descriptor_, &after) != 0) {
      code = LocalRegistryTransactionErrorCode::Io;
      detail =
        "failed to recheck bounded package source identity: " + std::string(std::strerror(errno));
      return false;
    }
    bool same = before_.st_dev == after.st_dev && before_.st_ino == after.st_ino &&
                before_.st_nlink == after.st_nlink && before_.st_size == after.st_size &&
                before_.st_mtime == after.st_mtime && before_.st_ctime == after.st_ctime;
#if defined(__APPLE__)
    same = same && before_.st_mtimespec.tv_nsec == after.st_mtimespec.tv_nsec &&
           before_.st_ctimespec.tv_nsec == after.st_ctimespec.tv_nsec;
#elif defined(__linux__)
    same = same && before_.st_mtim.tv_nsec == after.st_mtim.tv_nsec &&
           before_.st_ctim.tv_nsec == after.st_ctim.tv_nsec;
#endif
#endif
    code = same ? LocalRegistryTransactionErrorCode::None
                : LocalRegistryTransactionErrorCode::ConcurrentModification;
    detail = same ? std::string{} : "bounded package source changed while it was copied";
    return same;
  }

  [[nodiscard]] bool close(std::string &detail) noexcept {
#if defined(_WIN32)
    if (handle_ == INVALID_HANDLE_VALUE) {
      detail.clear();
      return true;
    }
    const HANDLE handle = handle_;
    handle_ = INVALID_HANDLE_VALUE;
    if (::CloseHandle(handle) == 0) {
      detail = "failed to close bounded package source: " + windows_error(::GetLastError());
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
      detail = "failed to close bounded package source: " + std::string(std::strerror(errno));
      return false;
    }
#endif
    detail.clear();
    return true;
  }

private:
#if defined(_WIN32)
  HANDLE handle_ = INVALID_HANDLE_VALUE;
  BY_HANDLE_FILE_INFORMATION before_{};
#else
  int descriptor_ = -1;
  struct stat before_{};
#endif
};

BoundedFileCopyResult copy_failure(LocalRegistryTransactionErrorCode code, std::string detail) {
  return {code, std::move(detail)};
}

BoundedFileCopyResult finish_copy_failure(BoundedSourceFile &source,
                                          ExclusiveStagedFileWriter &output,
                                          BoundedFileCopyResult failure) {
  std::string cleanup_detail;
  if (!source.close(cleanup_detail)) {
    append_detail(failure.detail, cleanup_detail);
    failure.code = LocalRegistryTransactionErrorCode::CleanupIncomplete;
  }
  cleanup_detail.clear();
  if (!output.close(cleanup_detail)) {
    append_detail(failure.detail, cleanup_detail);
    failure.code = LocalRegistryTransactionErrorCode::CleanupIncomplete;
  }
  return failure;
}

} // namespace

BoundedFileCopyResult copy_to_new_regular_file(const fs::path &source, const fs::path &destination,
                                               const FileDigest &expected,
                                               std::uintmax_t maximum_bytes) {
  if (expected.size > maximum_bytes) {
    return copy_failure(LocalRegistryTransactionErrorCode::LimitExceeded,
                        "package source exceeds the configured copy limit");
  }
  LocalRegistryTransactionErrorCode source_code = LocalRegistryTransactionErrorCode::None;
  std::string detail;
  BoundedSourceFile input;
  if (!input.open(source, source_code, detail)) {
    std::string close_detail;
    if (!input.close(close_detail)) {
      append_detail(detail, close_detail);
      source_code = LocalRegistryTransactionErrorCode::CleanupIncomplete;
    }
    return copy_failure(source_code, std::move(detail));
  }
  ExclusiveStagedFileWriter output;
  if (input.size() > maximum_bytes) {
    return finish_copy_failure(
      input, output,
      copy_failure(LocalRegistryTransactionErrorCode::LimitExceeded,
                   "package source grew beyond the configured copy limit"));
  }
  if (input.size() != expected.size) {
    return finish_copy_failure(
      input, output,
      copy_failure(LocalRegistryTransactionErrorCode::ConcurrentModification,
                   "package source size changed after its first digest"));
  }
  if (!output.create(destination, detail)) {
    return finish_copy_failure(
      input, output, copy_failure(LocalRegistryTransactionErrorCode::Io, std::move(detail)));
  }

  Sha256Digest digest;
  std::array<char, 64U * 1024U> buffer{};
  std::uintmax_t copied = 0U;
  while (copied < expected.size) {
    const auto requested =
      static_cast<std::size_t>(std::min<std::uintmax_t>(buffer.size(), expected.size - copied));
    std::size_t count = 0U;
    if (!input.read(std::span<char>(buffer.data(), requested), count, detail)) {
      return finish_copy_failure(
        input, output, copy_failure(LocalRegistryTransactionErrorCode::Io, std::move(detail)));
    }
    if (count == 0U) {
      return finish_copy_failure(
        input, output,
        copy_failure(LocalRegistryTransactionErrorCode::ConcurrentModification,
                     "package source became shorter while it was copied"));
    }
    const std::span<const char> bytes(buffer.data(), count);
    if (!output.write(bytes, detail)) {
      return finish_copy_failure(
        input, output, copy_failure(LocalRegistryTransactionErrorCode::Io, std::move(detail)));
    }
    const auto *digest_bytes = reinterpret_cast<const std::uint8_t *>(bytes.data());
    digest.update(std::span<const std::uint8_t>(digest_bytes, bytes.size()));
    copied += count;
  }

  std::size_t extra = 0U;
  if (!input.read(std::span<char>(buffer.data(), 1U), extra, detail)) {
    return finish_copy_failure(
      input, output, copy_failure(LocalRegistryTransactionErrorCode::Io, std::move(detail)));
  }
  if (extra != 0U) {
    const auto code = expected.size >= maximum_bytes
                        ? LocalRegistryTransactionErrorCode::LimitExceeded
                        : LocalRegistryTransactionErrorCode::ConcurrentModification;
    return finish_copy_failure(input, output,
                               copy_failure(code, "package source grew while it was copied"));
  }
  if (digest.finish_hex() != expected.sha256) {
    return finish_copy_failure(
      input, output,
      copy_failure(LocalRegistryTransactionErrorCode::ConcurrentModification,
                   "package source contents changed after its first digest"));
  }
  source_code = LocalRegistryTransactionErrorCode::None;
  if (!input.unchanged(source_code, detail)) {
    return finish_copy_failure(input, output, copy_failure(source_code, std::move(detail)));
  }
  if (!input.close(detail)) {
    std::string output_detail;
    (void)output.close(output_detail);
    append_detail(detail, output_detail);
    return copy_failure(LocalRegistryTransactionErrorCode::CleanupIncomplete, std::move(detail));
  }
  if (!output.close(detail))
    return copy_failure(LocalRegistryTransactionErrorCode::CleanupIncomplete, std::move(detail));
  return {};
}

} // namespace nebula::cli::local_registry_internal
