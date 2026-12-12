#pragma once

#include "artifact_digest.hpp"
#include "local_registry_types.hpp"

#include <filesystem>
#include <optional>
#include <string>
#include <vector>

namespace nebula::cli {

struct LocalRegistrySourceFile {
  std::filesystem::path source_path;
  std::filesystem::path relative_path;
};

struct LocalRegistryGeneratedFile {
  std::filesystem::path relative_path;
  std::string contents;
};

struct LocalRegistryTreeSnapshotResult {
  std::optional<DirectoryTreeSnapshot> value;
  LocalRegistryTransactionError error;

  [[nodiscard]] bool ok() const noexcept {
    return value.has_value() && error.code == LocalRegistryTransactionErrorCode::None;
  }
};

struct LocalRegistryStagePlan {
  std::filesystem::path source_root;
  std::vector<LocalRegistrySourceFile> source_files;
  std::vector<LocalRegistryGeneratedFile> generated_files;
  LocalRegistryTreeLimits limits;
};

// Validates and snapshots one complete package tree. Every entry is bounded;
// links/reparse points and special files are rejected; membership and contents
// must remain stable across the complete observation.
[[nodiscard]] LocalRegistryTreeSnapshotResult
snapshot_local_registry_tree(const std::filesystem::path &root,
                             const LocalRegistryTreeLimits &limits = {});

// Copies only explicit package inputs into an already-created private staging
// directory. Source and destination digests must agree before and after each
// copy, closing concurrent source mutation and partial-write paths.
[[nodiscard]] LocalRegistryTreeSnapshotResult
stage_local_registry_tree(const LocalRegistryStagePlan &plan,
                          const std::filesystem::path &staging_root);

} // namespace nebula::cli
