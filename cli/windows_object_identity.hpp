#pragma once

#if defined(_WIN32)

#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <array>
#include <cstdint>
#include <filesystem>
#include <string>

namespace nebula::cli {

// A filesystem object identity that remains valid on both NTFS and ReFS.
// BY_HANDLE_FILE_INFORMATION exposes only a 64-bit file index, which is not
// guaranteed to be unique on ReFS; FILE_ID_INFO supplies the full 128-bit ID.
struct WindowsObjectIdentity final {
  std::uint64_t volume_serial_number = 0U;
  std::array<std::uint8_t, 16U> file_id{};

  friend bool operator==(const WindowsObjectIdentity &, const WindowsObjectIdentity &) = default;
};

// Returns ERROR_SUCCESS or the exact Win32 error from FileIdInfo inspection.
// The output is updated only after a complete identity has been obtained.
[[nodiscard]] DWORD read_windows_object_identity(HANDLE handle,
                                                 WindowsObjectIdentity &identity) noexcept;

struct WindowsDeletionOpen final {
  HANDLE handle = INVALID_HANDLE_VALUE;
  DWORD error = ERROR_SUCCESS;
  unsigned attempts = 0;
};

// Reopen the same retained file. On success the caller owns the returned
// handle and must check its identity before setting the delete disposition.
[[nodiscard]] WindowsDeletionOpen reopen_windows_file_for_deletion(HANDLE file) noexcept;

enum class WindowsRemovalState : std::uint8_t { Absent, Replaced, Unconfirmed };

struct WindowsRemovalCheck final {
  WindowsRemovalState state;
  DWORD error;
  unsigned attempts;
};

// Only after a successful identity-bound disposition and handle close. Observe
// the name without requesting write or delete access to anything now there.
[[nodiscard]] WindowsRemovalCheck
confirm_windows_file_removal(const std::filesystem::path &path,
                             const WindowsObjectIdentity &original, std::uint64_t size) noexcept;

// Lock out competing delete and rename operations until the caller has
// verified the owner, object identity and directory contents.
[[nodiscard]] HANDLE lock_windows_directory(const std::filesystem::path &path) noexcept;

enum class WindowsDirectoryPhase : std::uint8_t {
  Active,
  WaitingForEmpty,
  Drained,
  DeletionBound,
  DeletionMarked,
};

// The caller owns handle. On failure it stays bound to the same directory,
// and phase records where cleanup can resume without revisiting a new path.
[[nodiscard]] bool delete_bound_windows_directory(const std::filesystem::path &path, HANDLE &handle,
                                                  WindowsDirectoryPhase &phase, std::string &detail);

} // namespace nebula::cli

#endif
