#pragma once

#include "local_registry_types.hpp"
#include "package_identity.hpp"

#include <filesystem>
#include <memory>

namespace nebula::cli {

struct LocalRegistryPackageLockBeginResult;

class LocalRegistryPackageLock final {
public:
  LocalRegistryPackageLock(const LocalRegistryPackageLock &) = delete;
  LocalRegistryPackageLock &operator=(const LocalRegistryPackageLock &) = delete;
  LocalRegistryPackageLock(LocalRegistryPackageLock &&) = delete;
  LocalRegistryPackageLock &operator=(LocalRegistryPackageLock &&) = delete;
  ~LocalRegistryPackageLock();

  // Explicit release lets callers report unlock/handle-close uncertainty.
  // The destructor remains an RAII fallback and emits a cleanup diagnostic if
  // explicit release was skipped.
  [[nodiscard]] LocalRegistryTransactionError release() noexcept;

private:
  struct Impl;
  explicit LocalRegistryPackageLock(std::unique_ptr<Impl> implementation);
  std::unique_ptr<Impl> impl_;

  friend struct LocalRegistryPackageLockBeginResult;
  friend LocalRegistryPackageLockBeginResult
  acquire_local_registry_package_lock(const std::filesystem::path &registry_root,
                                      const PackageIdentity &identity);
  friend LocalRegistryPackageLockBeginResult
  acquire_package_lock(const std::filesystem::path &registry_root, const PackageIdentity &identity,
                       bool exclusive);
};

struct LocalRegistryPackageLockBeginResult {
  std::unique_ptr<LocalRegistryPackageLock> lock;
  LocalRegistryTransactionError error;

  [[nodiscard]] bool ok() const noexcept {
    return lock != nullptr && error.code == LocalRegistryTransactionErrorCode::None;
  }
};

// Locks are persistent package-specific protocol files below the registry
// root. They are opened without following links/reparse points and provide
// cross-process writer exclusion on both POSIX and Windows.
[[nodiscard]] LocalRegistryPackageLockBeginResult
acquire_local_registry_package_lock(const std::filesystem::path &registry_root,
                                    const PackageIdentity &identity);

// Resolver/build readers take a shared lease over the same byte range. A
// force publish cannot switch the package directory until every reader drops
// its lease, while independent readers remain concurrent.
[[nodiscard]] LocalRegistryPackageLockBeginResult
acquire_local_registry_package_read_lease(const std::filesystem::path &registry_root,
                                          const PackageIdentity &identity);

} // namespace nebula::cli
