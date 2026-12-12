#pragma once

#include "local_registry_lock.hpp"
#include "package_identity.hpp"
#include "project.hpp"

#include <filesystem>
#include <memory>
#include <string>
#include <vector>

namespace nebula::cli::project_detail {

[[nodiscard]] std::filesystem::path
registry_root_for_manifest(const std::filesystem::path &manifest_path);

[[nodiscard]] bool validate_registry_identity_path(const std::filesystem::path &registry_root,
                                                   const PackageIdentity &identity,
                                                   std::string &detail);

[[nodiscard]] bool acquire_registry_read_lease(
  const std::filesystem::path &registry_root, const PackageIdentity &identity,
  std::unique_ptr<LocalRegistryPackageLock> &lease,
  std::vector<nebula::frontend::Diagnostic> &diagnostics, nebula::frontend::DiagnosticStage stage);

[[nodiscard]] bool acquire_locked_registry_read_leases(
  const ::ProjectLock &lock, std::vector<std::unique_ptr<LocalRegistryPackageLock>> &leases,
  std::vector<nebula::frontend::Diagnostic> &diagnostics, nebula::frontend::DiagnosticStage stage);

} // namespace nebula::cli::project_detail
