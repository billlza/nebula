#pragma once

#include "local_registry_tree.hpp"
#include "package_identity.hpp"

#include <cstdint>
#include <filesystem>
#include <string>
#include <utility>
#include <vector>

namespace nebula::cli {

struct LocalRegistryPublishPlan {
  std::filesystem::path registry_root;
  PackageIdentity identity;
  std::filesystem::path source_root;
  std::vector<LocalRegistrySourceFile> source_files;
  std::vector<LocalRegistryGeneratedFile> generated_files;
  bool force = false;
  LocalRegistryTreeLimits limits;

  LocalRegistryPublishPlan(std::filesystem::path root, PackageIdentity package_identity,
                           std::filesystem::path package_source_root)
      : registry_root(std::move(root)), identity(std::move(package_identity)),
        source_root(std::move(package_source_root)) {}
};

enum class LocalRegistryPublishDisposition : std::uint8_t {
  None,
  Published,
  Unchanged,
  Replaced,
};

struct LocalRegistryPublishResult {
  LocalRegistryPublishDisposition disposition = LocalRegistryPublishDisposition::None;
  std::filesystem::path published_root;
  LocalRegistryTransactionError error;

  [[nodiscard]] bool ok() const noexcept {
    return disposition != LocalRegistryPublishDisposition::None &&
           error.code == LocalRegistryTransactionErrorCode::None;
  }
};

// Stages a bounded immutable source snapshot and publishes a complete package.
// Forced replacement first preserves the old tree in a unique sibling backup;
// an install failure restores that backup before returning.
[[nodiscard]] LocalRegistryPublishResult
publish_local_registry_package(const LocalRegistryPublishPlan &plan);

#if defined(NEBULA_LOCAL_REGISTRY_TRANSACTION_TESTING)
namespace local_registry_transaction_testing {

enum class Fault : std::uint8_t {
  InstallStaging,
  RestoreBackup,
  RemoveBackup,
};

void fail_next(Fault fault) noexcept;

} // namespace local_registry_transaction_testing
#endif

} // namespace nebula::cli
