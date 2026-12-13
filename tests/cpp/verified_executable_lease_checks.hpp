#pragma once

#include "cli/verified_executable_lease.hpp"
#include "cli/verified_executable_lease_test_hooks.hpp"

#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <string>
#include <string_view>
#include <system_error>
#include <thread>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace nebula::test::lease {

inline bool expect(bool condition, const std::string &message) {
  if (condition)
    return true;
  std::cerr << "verified executable lease test failed: " << message << '\n';
  return false;
}

#if defined(_WIN32)
inline constexpr std::string_view kPostDeletionReplacement = "post-deletion-cleanup-replacement";
inline DWORD post_deletion_replacement_error = ERROR_SUCCESS;

inline void
replace_deleted_lease_before_absence_check(const std::filesystem::path &lease_path) noexcept {
  HANDLE replacement = ::CreateFileW(lease_path.c_str(), GENERIC_WRITE,
                                     FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                                     nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
  if (replacement == INVALID_HANDLE_VALUE) {
    post_deletion_replacement_error = ::GetLastError();
    return;
  }

  DWORD written = 0U;
  if (::WriteFile(replacement, kPostDeletionReplacement.data(),
                  static_cast<DWORD>(kPostDeletionReplacement.size()), &written, nullptr) == 0) {
    post_deletion_replacement_error = ::GetLastError();
  } else if (written != static_cast<DWORD>(kPostDeletionReplacement.size())) {
    post_deletion_replacement_error = ERROR_WRITE_FAULT;
  }
  if (::CloseHandle(replacement) == 0 && post_deletion_replacement_error == ERROR_SUCCESS)
    post_deletion_replacement_error = ::GetLastError();
}

inline bool check_windows_cleanup(const std::filesystem::path &public_executable,
                                  const cli::FileDigest &digest) {
  namespace fs = std::filesystem;
  bool ok = true;
  std::error_code error;
  auto retained =
    cli::begin_verified_executable_lease(public_executable, digest);
  ok &= expect(retained.ok(), "last-reader fixture must acquire a lease");
  if (retained.ok()) {
    const auto private_path = retained.lease->execution_path();
    HANDLE reader = ::CreateFileW(private_path.c_str(), GENERIC_READ,
                                   FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                                   nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    ok &= expect(reader != INVALID_HANDLE_VALUE, "lease must admit a delete-sharing reader");
    if (reader != INVALID_HANDLE_VALUE) {
      bool released = false;
      std::thread release([&] {
        ::Sleep(45);
        released = ::CloseHandle(reader) != 0;
      });
      const auto cleaned = retained.lease->cleanup();
      release.join();
      ok &= expect(released && cleaned.ok() && cleaned.owned_cleanup_complete() &&
                     !retained.lease->active(),
                   "lease cleanup must confirm the last reader's exit: " + cleaned.error.detail);
      ok &= expect(!fs::exists(private_path, error) && !error,
                   "released reader must leave no private entry");
    }
  }

  auto post_deletion_replaced =
    cli::begin_verified_executable_lease(public_executable, digest);
  ok &=
    expect(post_deletion_replaced.ok(), "post-deletion replacement fixture must acquire a lease");
  if (post_deletion_replaced.ok()) {
    using namespace cli::verified_executable_lease_testing;
    const fs::path private_path = post_deletion_replaced.lease->execution_path();
    post_deletion_replacement_error = ERROR_SUCCESS;
    inject_post_deletion_cleanup_setup_once(replace_deleted_lease_before_absence_check);
    const auto conflict = post_deletion_replaced.lease->cleanup();
    ok &= expect(!post_deletion_cleanup_setup_pending(),
                 "post-deletion replacement hook must be consumed");
    ok &= expect(post_deletion_replacement_error == ERROR_SUCCESS,
                 "post-deletion replacement must be created; error=" +
                   std::to_string(post_deletion_replacement_error));
    ok &= expect(!conflict.ok() &&
                   conflict.error.code ==
                     cli::VerifiedExecutableLeaseErrorCode::ConcurrentModification &&
                   conflict.owned_cleanup_complete() && !post_deletion_replaced.lease->active(),
                 "cleanup must classify a post-deletion replacement as an owned-complete "
                 "concurrent modification");
    std::ifstream replacement(private_path, std::ios::binary);
    const std::string contents((std::istreambuf_iterator<char>(replacement)),
                               std::istreambuf_iterator<char>());
    ok &= expect((replacement.good() || replacement.eof()) && contents == kPostDeletionReplacement,
                 "cleanup must preserve the post-deletion replacement bytes");
    replacement.close();
    fs::remove(private_path, error);
    ok &= expect(!error, "post-deletion replacement fixture must be removable");
  }
  return ok;
}
#endif

} // namespace nebula::test::lease
