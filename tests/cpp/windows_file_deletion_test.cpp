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
  return ok ? 0 : 1;
}
