#include "cli/windows_object_identity.hpp"

#include <filesystem>
#include <iostream>
#include <string>
#include <thread>

namespace {

namespace fs = std::filesystem;

bool check(bool ok, const char *operation, DWORD error) {
  if (!ok)
    std::cerr << operation << " failed with Win32 error " << error << '\n';
  return ok;
}

bool close_handle(HANDLE handle) {
  if (::CloseHandle(handle))
    return true;
  return check(false, "CloseHandle", ::GetLastError());
}

bool exercise(const fs::path &path, HANDLE reader) {
  using nebula::cli::reopen_windows_file_for_deletion;
  constexpr DWORD sharing = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE;
  HANDLE bound = ::CreateFileW(path.c_str(), GENERIC_READ, sharing, nullptr, OPEN_EXISTING,
                               FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
  if (bound == INVALID_HANDLE_VALUE) {
    const auto error = ::GetLastError();
    close_handle(reader);
    return check(false, "open transition handle", error);
  }

  const auto busy = reopen_windows_file_for_deletion(bound);
  bool ok = check(busy.handle == INVALID_HANDLE_VALUE && busy.error == ERROR_SHARING_VIOLATION &&
                    busy.attempts == 9,
                  "retain a persistent sharing conflict through the retry limit", busy.error);
  if (busy.handle != INVALID_HANDLE_VALUE)
    ok &= close_handle(busy.handle);

  // The same handle must still work when the conflicting reader closes.
  bool closed = false;
  std::thread release_reader([&] {
    ::Sleep(24);
    closed = close_handle(reader);
  });
  const auto ready = reopen_windows_file_for_deletion(bound);
  release_reader.join();
  ok &= closed;
  ok &= check(ready.handle != INVALID_HANDLE_VALUE && ready.error == ERROR_SUCCESS &&
                ready.attempts > 0 && ready.attempts <= 9,
              "recover after reader release", ready.error);
  if (ready.handle != INVALID_HANDLE_VALUE) {
    nebula::cli::WindowsObjectIdentity original;
    nebula::cli::WindowsObjectIdentity recovered;
    const DWORD before = nebula::cli::read_windows_object_identity(bound, original);
    const DWORD after = nebula::cli::read_windows_object_identity(ready.handle, recovered);
    ok &= check(before == ERROR_SUCCESS, "read bound file identity", before);
    ok &= check(after == ERROR_SUCCESS, "read reopened file identity", after);
    ok &= check(original == recovered, "retain original identity", ERROR_FILE_INVALID);
    ok &= close_handle(ready.handle);
  }

  const auto uncontended = reopen_windows_file_for_deletion(bound);
  ok &= check(uncontended.handle != INVALID_HANDLE_VALUE && uncontended.attempts == 1 &&
                uncontended.error == ERROR_SUCCESS,
              "uncontended reopen", uncontended.error);
  if (uncontended.handle != INVALID_HANDLE_VALUE)
    ok &= close_handle(uncontended.handle);
  ok &= close_handle(bound);
  std::cout << "persistent attempts=" << busy.attempts << " transient attempts=" << ready.attempts
            << " uncontended attempts=" << uncontended.attempts << '\n';
  return ok;
}

bool exercise_marked_file(const fs::path &path, DWORD hold_ms, unsigned max_drain_attempts) {
  using nebula::cli::confirm_windows_file_removal;
  using nebula::cli::WindowsRemovalState;
  constexpr DWORD sharing = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE;
  HANDLE reader = ::CreateFileW(path.c_str(), GENERIC_READ, sharing, nullptr, CREATE_NEW,
                                FILE_ATTRIBUTE_NORMAL, nullptr);
  if (reader == INVALID_HANDLE_VALUE)
    return check(false, "create last-reader fixture", ::GetLastError());

  nebula::cli::WindowsObjectIdentity original;
  const DWORD identity_error = nebula::cli::read_windows_object_identity(reader, original);
  if (identity_error != ERROR_SUCCESS || !::DeleteFileW(path.c_str())) {
    const auto error = identity_error != ERROR_SUCCESS ? identity_error : ::GetLastError();
    close_handle(reader);
    if (!::DeleteFileW(path.c_str()))
      check(false, "remove failed reader fixture", ::GetLastError());
    return check(false, "mark retained file for deletion", error);
  }

  const auto start = ::GetTickCount64();
  const auto pending = confirm_windows_file_removal(path, original, 0);
  const auto waited = ::GetTickCount64() - start;
  // A filesystem may unlink the name immediately. A linked entry or an
  // inaccessible name must not be reported as absent or as a replacement.
  const auto attrs = ::GetFileAttributesW(path.c_str());
  const auto error = attrs == INVALID_FILE_ATTRIBUTES ? ::GetLastError() : ERROR_SUCCESS;
  const bool absent = error == ERROR_FILE_NOT_FOUND || error == ERROR_PATH_NOT_FOUND;
  const bool exhausted = pending.attempts == 23 || (pending.attempts < 23 && waited >= 2000);
  bool ok = check(absent ? pending.state == WindowsRemovalState::Absent
                         : pending.state == WindowsRemovalState::Unconfirmed && exhausted,
                  "confirm only a missing name", pending.error);
  bool closed = false;
  std::thread release_reader([&] {
    ::Sleep(hold_ms);
    closed = close_handle(reader);
  });
  const auto drained = confirm_windows_file_removal(path, original, 0);
  release_reader.join();
  ok &= closed;
  ok &= check(drained.state == WindowsRemovalState::Absent && drained.error == ERROR_SUCCESS &&
                drained.attempts > 0 && drained.attempts <= max_drain_attempts,
              "confirm removal after the last reader closes", drained.error);
  const auto gone = confirm_windows_file_removal(path, original, 0);
  ok &= check(gone.state == WindowsRemovalState::Absent && gone.attempts == 1,
              "confirm absence immediately", gone.error);

  if (!::CreateDirectoryW(path.c_str(), nullptr))
    return check(false, "create replacement directory", ::GetLastError());
  const auto replaced = confirm_windows_file_removal(path, original, 0);
  ok &= check(replaced.state == WindowsRemovalState::Replaced && replaced.attempts == 1,
              "report a replacement without waiting", replaced.error);
  if (!::RemoveDirectoryW(path.c_str()))
    ok &= check(false, "preserve replacement directory", ::GetLastError());
  std::cout << "hold_ms=" << hold_ms << " pending_ms=" << waited
            << " marked attempts=" << pending.attempts << " drained attempts=" << drained.attempts
            << " absent attempts=" << gone.attempts << '\n';
  return ok;
}

// A successful DeleteFile can leave the entry linked until its last reader
// closes. Exercise this with real handles, separately from a file that nobody
// has requested to delete.
bool exercise_directory(const fs::path &path) {
  using nebula::cli::delete_bound_windows_directory;
  using nebula::cli::WindowsDirectoryPhase;
  const auto child = path / "unit.o";
  if (!::CreateDirectoryW(path.c_str(), nullptr))
    return check(false, "create directory fixture", ::GetLastError());
  HANDLE directory = nebula::cli::lock_windows_directory(path);
  if (directory == INVALID_HANDLE_VALUE) {
    const auto error = ::GetLastError();
    if (!::RemoveDirectoryW(path.c_str()))
      check(false, "remove unbound fixture", ::GetLastError());
    return check(false, "bind directory fixture", error);
  }
  constexpr DWORD sharing = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE;
  HANDLE reader = ::CreateFileW(child.c_str(), GENERIC_READ, sharing, nullptr, CREATE_NEW,
                                FILE_ATTRIBUTE_NORMAL, nullptr);
  if (reader == INVALID_HANDLE_VALUE) {
    const auto error = ::GetLastError();
    close_handle(directory);
    if (!::RemoveDirectoryW(path.c_str()))
      check(false, "remove empty fixture", ::GetLastError());
    return check(false, "create retained entry", error);
  }

  const HANDLE original = directory;
  auto phase = WindowsDirectoryPhase::Active;
  std::string detail;
  const bool removed = delete_bound_windows_directory(path, directory, phase, detail);
  bool ok = !removed && phase == WindowsDirectoryPhase::WaitingForEmpty &&
            directory == original && detail.find("attempts=9") != std::string::npos;
  if (!ok)
    std::cerr << "a nonempty directory must stay bound after the last attempt: " << detail << '\n';
  if (::GetFileAttributesW(child.c_str()) == INVALID_FILE_ATTRIBUTES)
    ok &= check(false, "retain the unmarked entry", ::GetLastError());

  if (!::DeleteFileW(child.c_str())) {
    const auto error = ::GetLastError();
    close_handle(reader);
    if (directory != INVALID_HANDLE_VALUE)
      close_handle(directory);
    if (!::DeleteFileW(child.c_str()) || !::RemoveDirectoryW(path.c_str()))
      check(false, "remove retained fixture after error", ::GetLastError());
    return check(false, "request entry deletion", error);
  }
  bool closed = false;
  std::thread release_reader([&] {
    ::Sleep(45);
    closed = close_handle(reader);
  });
  detail.clear();
  const bool completed = delete_bound_windows_directory(path, directory, phase, detail);
  release_reader.join();
  if (!completed || !closed || phase != WindowsDirectoryPhase::DeletionMarked ||
      directory != INVALID_HANDLE_VALUE) {
    std::cerr << "last reader release did not complete bound directory cleanup: " << detail << '\n';
    if (directory != INVALID_HANDLE_VALUE)
      close_handle(directory);
    if (!::RemoveDirectoryW(path.c_str()))
      check(false, "remove directory fixture after error", ::GetLastError());
    return false;
  }
  if (::GetFileAttributesW(path.c_str()) != INVALID_FILE_ATTRIBUTES)
    return check(false, "remove drained directory", ERROR_ALREADY_EXISTS);
  const auto error = ::GetLastError();
  ok &= check(error == ERROR_FILE_NOT_FOUND || error == ERROR_PATH_NOT_FOUND,
              "verify directory absence", error);
  return ok;
}

} // namespace

int main() {
  const auto path =
    fs::temp_directory_path() / ("nebula-sharing-" + std::to_string(::GetCurrentProcessId()) + "-" +
                                 std::to_string(::GetTickCount64()) + ".tmp");
  HANDLE reader = ::CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, CREATE_NEW,
                                FILE_ATTRIBUTE_NORMAL, nullptr);
  if (reader == INVALID_HANDLE_VALUE) {
    std::cerr << "could not create reader fixture: " << ::GetLastError() << '\n';
    return 1;
  }
  bool ok = exercise(path, reader);
  if (!::DeleteFileW(path.c_str()))
    ok &= check(false, "remove reader fixture", ::GetLastError());
  auto marked_path = path;
  marked_path += L".marked";
  ok &= exercise_marked_file(marked_path, 45, 9);
  // Keep a reader beyond the old 255 ms schedule. Release must still be
  // observed, while an indefinitely held reader must exhaust the grace period.
  ok &= exercise_marked_file(marked_path, 750, 23);
  auto directory_path = path;
  directory_path += L".dir";
  ok &= exercise_directory(directory_path);
  return ok ? 0 : 1;
}
