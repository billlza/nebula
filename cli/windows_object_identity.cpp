// MinGW can default to an SDK surface without FileIdInfo. Request the API
// needed for the full 128-bit identity before this translation unit includes
// Windows headers. Keep any explicit target selected by the toolchain.
#if defined(_WIN32) && !defined(_WIN32_WINNT)
#define _WIN32_WINNT 0x0602
#endif

#include "cli/windows_object_identity.hpp"

#if !defined(_WIN32)
#error "windows_object_identity.cpp must only be compiled for Windows targets"
#endif

#include <algorithm>
#include <cstring>
#include <system_error>

namespace nebula::cli {
namespace {

// Reopening a file and checking an owned directory each allow 255 ms of sleeps.
constexpr std::array<DWORD, 8> kDeletionDelaysMs{1, 2, 4, 8, 16, 32, 64, 128};

constexpr bool all_file_id_bytes(const std::array<std::uint8_t, 16U> &file_id,
                                 std::uint8_t expected) noexcept {
  for (std::uint8_t byte : file_id) {
    if (byte != expected)
      return false;
  }
  return true;
}

constexpr bool usable_file_id(const std::array<std::uint8_t, 16U> &file_id) noexcept {
  return !all_file_id_bytes(file_id, 0U) && !all_file_id_bytes(file_id, 0xffU);
}

constexpr std::array<std::uint8_t, 16U> kUnsupportedFileId{};
constexpr std::array<std::uint8_t, 16U> kUnavailableFileId{0xffU, 0xffU, 0xffU, 0xffU, 0xffU, 0xffU,
                                                           0xffU, 0xffU, 0xffU, 0xffU, 0xffU, 0xffU,
                                                           0xffU, 0xffU, 0xffU, 0xffU};
constexpr std::array<std::uint8_t, 16U> kUsableFileId{1U, 0U, 0U, 0U, 0U, 0U, 0U, 0U,
                                                      0U, 0U, 0U, 0U, 0U, 0U, 0U, 0U};
static_assert(!usable_file_id(kUnsupportedFileId));
static_assert(!usable_file_id(kUnavailableFileId));
static_assert(usable_file_id(kUsableFileId));

} // namespace

DWORD read_windows_object_identity(HANDLE handle, WindowsObjectIdentity &identity) noexcept {
  if (handle == nullptr || handle == INVALID_HANDLE_VALUE)
    return ERROR_INVALID_HANDLE;

  FILE_ID_INFO information{};
  if (::GetFileInformationByHandleEx(handle, FileIdInfo, &information, sizeof(information)) == 0) {
    return ::GetLastError();
  }

  WindowsObjectIdentity inspected;
  inspected.volume_serial_number = static_cast<std::uint64_t>(information.VolumeSerialNumber);
  static_assert(sizeof(information.FileId.Identifier) == sizeof(inspected.file_id));
  std::memcpy(inspected.file_id.data(), information.FileId.Identifier, inspected.file_id.size());
  if (!usable_file_id(inspected.file_id))
    return ERROR_NOT_SUPPORTED;
  identity = inspected;
  return ERROR_SUCCESS;
}

WindowsDeletionOpen reopen_windows_file_for_deletion(HANDLE file) noexcept {
  // A reader that still denies delete sharing can outlive process exit.
  // Keep the original handle open throughout and retry only sharing conflicts.
  constexpr DWORD sharing = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE;
  for (unsigned attempt = 0;; ++attempt) {
    HANDLE next = ::ReOpenFile(file, GENERIC_READ | DELETE, sharing, FILE_FLAG_OPEN_REPARSE_POINT);
    if (next != INVALID_HANDLE_VALUE)
      return {next, ERROR_SUCCESS, attempt + 1};
    const DWORD error = ::GetLastError();
    if (error != ERROR_SHARING_VIOLATION || attempt == kDeletionDelaysMs.size())
      return {INVALID_HANDLE_VALUE, error, attempt + 1};
    ::Sleep(kDeletionDelaysMs[attempt]);
  }
}

WindowsRemovalCheck confirm_windows_file_removal(const std::filesystem::path &path,
                                                const WindowsObjectIdentity &original,
                                                std::uint64_t size) noexcept {
  // An outstanding reader can keep a delete-marked name visible or make it
  // temporarily inaccessible. Only an explicit missing-path result is success.
  using State = WindowsRemovalState;
  constexpr DWORD sharing = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE;
  // After disposition and close, a delete-sharing reader can keep the name
  // pending beyond the initial backoff. Only observe it, never delete by name.
  constexpr DWORD grace_ms = 2000;
  constexpr unsigned max_attempts = 23; // Initial check, 8 fast retries, then up to 14 at 128 ms.
  const auto start = ::GetTickCount64();
  for (unsigned attempt = 0;; ++attempt) {
    const unsigned attempts = attempt + 1;
    DWORD error = ERROR_SUCCESS;
    const DWORD attributes = ::GetFileAttributesW(path.c_str());
    if (attributes == INVALID_FILE_ATTRIBUTES) {
      error = ::GetLastError();
    } else if ((attributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0) {
      return {State::Replaced, ERROR_SUCCESS, attempts};
    } else {
      HANDLE observed = ::CreateFileW(path.c_str(), FILE_READ_ATTRIBUTES, sharing, nullptr,
                                      OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
      if (observed == INVALID_HANDLE_VALUE) {
        error = ::GetLastError();
      } else {
        WindowsObjectIdentity current;
        DWORD inspection = read_windows_object_identity(observed, current);
        LARGE_INTEGER length{};
        if (inspection == ERROR_SUCCESS && !::GetFileSizeEx(observed, &length))
          inspection = ::GetLastError();
        if (!::CloseHandle(observed))
          return {State::Unconfirmed, ::GetLastError(), attempts};
        if (inspection != ERROR_SUCCESS)
          return {State::Unconfirmed, inspection, attempts};
        if (current != original || static_cast<std::uint64_t>(length.QuadPart) != size)
          return {State::Replaced, ERROR_SUCCESS, attempts};
      }
    }

    if (error == ERROR_FILE_NOT_FOUND || error == ERROR_PATH_NOT_FOUND)
      return {State::Absent, ERROR_SUCCESS, attempts};
    if (error != ERROR_SUCCESS && error != ERROR_ACCESS_DENIED && error != ERROR_DELETE_PENDING &&
        error != ERROR_SHARING_VIOLATION)
      return {State::Unconfirmed, error, attempts};
    const auto elapsed = ::GetTickCount64() - start;
    if (attempts >= max_attempts || elapsed >= grace_ms)
      return {State::Unconfirmed, error, attempts};
    const DWORD delay =
      attempt < kDeletionDelaysMs.size() ? kDeletionDelaysMs[attempt] : kDeletionDelaysMs.back();
    ::Sleep(std::min(delay, grace_ms - static_cast<DWORD>(elapsed)));
  }
}

namespace {

constexpr DWORD kDirectoryFlags = FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT;
constexpr DWORD kDirectorySharing = FILE_SHARE_READ | FILE_SHARE_WRITE;

std::string directory_error(DWORD error) {
  return std::system_category().message(static_cast<int>(error));
}

// Keep the old handle open until the new one is known to name the same plain
// directory. In particular, a path replacement cannot redirect disposition.
bool change_directory_handle(const std::filesystem::path &path, HANDLE &held, DWORD access,
                             DWORD sharing, std::string &detail) {
  WindowsObjectIdentity original;
  DWORD error = read_windows_object_identity(held, original);
  if (error != ERROR_SUCCESS) {
    detail = "failed to identify retained directory: " + directory_error(error);
    return false;
  }
  HANDLE next = ::CreateFileW(path.c_str(), access, sharing, nullptr, OPEN_EXISTING,
                              kDirectoryFlags, nullptr);
  if (next == INVALID_HANDLE_VALUE) {
    detail = "failed to bind directory for cleanup: " + directory_error(::GetLastError());
    return false;
  }

  WindowsObjectIdentity current;
  BY_HANDLE_FILE_INFORMATION info{};
  error = read_windows_object_identity(next, current);
  if (error == ERROR_SUCCESS && !::GetFileInformationByHandle(next, &info))
    error = ::GetLastError();
  if (error == ERROR_SUCCESS &&
      (original != current || (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) == 0 ||
       (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0)) {
    error = ERROR_FILE_INVALID;
  }
  if (error == ERROR_SUCCESS && !::CloseHandle(held))
    error = ::GetLastError();
  if (error != ERROR_SUCCESS) {
    const DWORD close_error = ::CloseHandle(next) ? ERROR_SUCCESS : ::GetLastError();
    detail = "directory identity handoff failed: " + directory_error(error);
    if (close_error != ERROR_SUCCESS)
      detail += "; failed to close rejected directory handle: " + directory_error(close_error);
    return false;
  }
  held = next;
  return true;
}

} // namespace

HANDLE lock_windows_directory(const std::filesystem::path &path) noexcept {
  // Metadata-only access does not enforce sharing. FILE_LIST_DIRECTORY does,
  // and unlike DELETE it still permits directory iteration during the build.
  return ::CreateFileW(path.c_str(), FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES | READ_CONTROL,
                       kDirectorySharing, nullptr, OPEN_EXISTING, kDirectoryFlags, nullptr);
}

bool delete_bound_windows_directory(const std::filesystem::path &path, HANDLE &handle,
                                     WindowsDirectoryPhase &phase, std::string &detail) {
  if (phase == WindowsDirectoryPhase::Active || phase == WindowsDirectoryPhase::WaitingForEmpty) {
    // A removed child may remain listed until its last reader closes. Keep
    // the original no-delete-sharing handle during the wait. A later cleanup
    // must not remove entries that appeared after the initial enumeration.
    phase = WindowsDirectoryPhase::WaitingForEmpty;
    for (unsigned attempt = 0;; ++attempt) {
      std::error_code error;
      const bool empty = std::filesystem::is_empty(path, error);
      if (error) {
        detail = "failed to check bound directory before deletion: " + error.message();
        return false;
      }
      if (empty)
        break;
      if (attempt == kDeletionDelaysMs.size()) {
        detail = "bound directory is still nonempty after child cleanup (attempts=" +
                 std::to_string(attempt + 1) + ")";
        return false;
      }
      ::Sleep(kDeletionDelaysMs[attempt]);
    }
    // Retain a live identity while releasing the no-delete-sharing lock.
    if (!change_directory_handle(path, handle, FILE_READ_ATTRIBUTES,
                                 kDirectorySharing | FILE_SHARE_DELETE, detail))
      return false;
    phase = WindowsDirectoryPhase::Drained;
  }
  if (phase == WindowsDirectoryPhase::Drained) {
    if (!change_directory_handle(path, handle, FILE_READ_ATTRIBUTES | DELETE, kDirectorySharing,
                                 detail))
      return false;
    phase = WindowsDirectoryPhase::DeletionBound;
  }
  if (phase == WindowsDirectoryPhase::DeletionBound) {
    FILE_DISPOSITION_INFO disposition{};
    disposition.DeleteFile = TRUE;
    if (!::SetFileInformationByHandle(handle, FileDispositionInfo, &disposition,
                                      sizeof(disposition))) {
      detail = "failed to mark bound directory for deletion: " + directory_error(::GetLastError());
      return false;
    }
    phase = WindowsDirectoryPhase::DeletionMarked;
  }
  if (handle != INVALID_HANDLE_VALUE && !::CloseHandle(handle)) {
    detail = "failed to close directory marked for deletion: " + directory_error(::GetLastError());
    return false;
  }
  handle = INVALID_HANDLE_VALUE;
  return true;
}

} // namespace nebula::cli
