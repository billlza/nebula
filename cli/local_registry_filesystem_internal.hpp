#pragma once

#include "artifact_digest.hpp"
#include "local_registry_types.hpp"

#include <filesystem>
#include <span>
#include <string>
#include <string_view>

namespace nebula::cli::local_registry_internal {

[[nodiscard]] LocalRegistryTransactionError make_error(LocalRegistryTransactionErrorCode code,
                                                       std::string operation,
                                                       std::filesystem::path path,
                                                       std::string detail);
void append_detail(std::string &detail, std::string_view addition);

[[nodiscard]] bool inspect_plain_directory(const std::filesystem::path &path, bool allow_missing,
                                           std::string &detail);
[[nodiscard]] bool ensure_plain_directory(const std::filesystem::path &path, std::string &detail);
[[nodiscard]] bool inspect_relative_path(const std::filesystem::path &path,
                                         const LocalRegistryTreeLimits &limits,
                                         std::string &detail);
[[nodiscard]] bool cleanup_tree(const std::filesystem::path &path, std::string &detail);
[[nodiscard]] bool write_new_regular_file(const std::filesystem::path &path,
                                          std::span<const char> contents, std::string &detail);

struct BoundedFileCopyResult {
  LocalRegistryTransactionErrorCode code = LocalRegistryTransactionErrorCode::None;
  std::string detail;

  [[nodiscard]] bool ok() const noexcept {
    return code == LocalRegistryTransactionErrorCode::None && detail.empty();
  }
};

// Reopens the source without following its final component, binds the native
// handle to the first digest's size and contents, and streams no more than the
// configured maximum into one exclusively-created destination. On failure the
// transaction owner discards its complete staging root, including any partial
// destination created before a read or digest error.
[[nodiscard]] BoundedFileCopyResult
copy_to_new_regular_file(const std::filesystem::path &source,
                         const std::filesystem::path &destination, const FileDigest &expected,
                         std::uintmax_t maximum_bytes);

// Private directories back transaction staging and persistent lock state.
// POSIX requires owner-only mode/ownership; Windows requires a protected DACL
// on a persistent-ACL filesystem.
[[nodiscard]] bool create_private_directory(const std::filesystem::path &path, bool &already_exists,
                                            std::string &detail);
[[nodiscard]] bool validate_existing_private_directory(const std::filesystem::path &path,
                                                       std::string &detail);
[[nodiscard]] bool ensure_private_directory(const std::filesystem::path &path, std::string &detail);

#if defined(_WIN32)
[[nodiscard]] std::string windows_error(unsigned long error);
[[nodiscard]] bool path_is_reparse_point(const std::filesystem::path &path, std::string &detail);
#endif

} // namespace nebula::cli::local_registry_internal
