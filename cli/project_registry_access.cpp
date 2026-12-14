#include "cli/project_registry_access_internal.hpp"

#include "cli/project_path_identity_internal.hpp"

#include <cstdlib>
#include <set>
#include <system_error>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace nebula::cli::project_detail {
namespace {

using nebula::frontend::DiagnosticRisk;
using nebula::frontend::Severity;

std::filesystem::path
default_registry_root_for_manifest(const std::filesystem::path &manifest_path) {
  return manifest_path.parent_path() / ".nebula" / "registry";
}

bool inspect_plain_registry_path(const std::filesystem::path &path, bool expect_directory,
                                 std::string &detail) {
  std::error_code error;
  const std::filesystem::file_status status = std::filesystem::symlink_status(path, error);
  if (error == std::errc::no_such_file_or_directory ||
      status.type() == std::filesystem::file_type::not_found) {
    detail.clear();
    return true;
  }
  if (error) {
    detail = "could not inspect registry path `" + path.string() + "`: " + error.message();
    return false;
  }
  if (std::filesystem::is_symlink(status)) {
    detail = "registry path is a symbolic link or reparse point: " + path.string();
    return false;
  }
#if defined(_WIN32)
  const DWORD attributes = ::GetFileAttributesW(path.c_str());
  if (attributes == INVALID_FILE_ATTRIBUTES) {
    detail = "could not inspect registry Windows attributes: " + path.string();
    return false;
  }
  if ((attributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0U) {
    detail = "registry path is a Windows reparse point: " + path.string();
    return false;
  }
#endif
  if ((expect_directory && !std::filesystem::is_directory(status)) ||
      (!expect_directory && !std::filesystem::is_regular_file(status))) {
    detail = "registry path has an unexpected file type: " + path.string();
    return false;
  }
  detail.clear();
  return true;
}

} // namespace

std::filesystem::path registry_root_for_manifest(const std::filesystem::path &manifest_path) {
  const char *registry_root_environment = std::getenv("NEBULA_REGISTRY_ROOT");
  std::filesystem::path configured;
  if (registry_root_environment != nullptr && *registry_root_environment != '\0') {
    configured = std::filesystem::path(registry_root_environment);
  } else {
    configured = default_registry_root_for_manifest(manifest_path);
  }
  std::error_code error;
  const std::filesystem::path absolute = std::filesystem::absolute(configured, error);
  return (error ? configured : absolute).lexically_normal();
}

bool validate_registry_identity_path(const std::filesystem::path &registry_root,
                                     const PackageIdentity &identity, std::string &detail) {
  if (registry_root.empty() || !registry_root.is_absolute()) {
    detail = "registry root must be an absolute path";
    return false;
  }
  const std::filesystem::path package_root = registry_root / identity.name();
  const std::filesystem::path version_root = registry_root / identity.registry_relative_path();
  const std::filesystem::path manifest_path = version_root / "nebula.toml";
  if (!inspect_plain_registry_path(registry_root, true, detail) ||
      !inspect_plain_registry_path(package_root, true, detail) ||
      !inspect_plain_registry_path(version_root, true, detail) ||
      !inspect_plain_registry_path(manifest_path, false, detail)) {
    return false;
  }

  std::error_code exists_error;
  if (!std::filesystem::exists(manifest_path, exists_error)) {
    if (exists_error) {
      detail = "could not inspect registry manifest: " + exists_error.message();
      return false;
    }
    return true;
  }
  std::error_code root_error;
  const std::filesystem::path canonical_root =
    std::filesystem::canonical(registry_root, root_error);
  std::error_code manifest_error;
  const std::filesystem::path canonical_manifest =
    std::filesystem::canonical(manifest_path, manifest_error);
  if (root_error || manifest_error) {
    detail = root_error ? "could not canonicalize registry root: " + root_error.message()
                        : "could not canonicalize registry manifest: " + manifest_error.message();
    return false;
  }
  std::error_code relative_error;
  const std::filesystem::path relative =
    std::filesystem::relative(canonical_manifest, canonical_root, relative_error);
  if (relative_error || relative.empty()) {
    detail = relative_error
               ? "could not prove registry manifest containment: " + relative_error.message()
               : "registry manifest does not name a strict descendant";
    return false;
  }
  for (const std::filesystem::path &component : relative) {
    if (component == "..") {
      detail = "registry manifest escapes the canonical registry root";
      return false;
    }
  }
  detail.clear();
  return true;
}

bool acquire_registry_read_lease(const std::filesystem::path &registry_root,
                                 const PackageIdentity &identity,
                                 std::unique_ptr<LocalRegistryPackageLock> &lease,
                                 std::vector<nebula::frontend::Diagnostic> &diagnostics,
                                 nebula::frontend::DiagnosticStage stage) {
  LocalRegistryPackageLockBeginResult acquired =
    acquire_local_registry_package_read_lease(registry_root, identity);
  if (!acquired.ok()) {
    diagnostics.push_back(::make_cli_diag(
      Severity::Error, "NBL-CLI-REGISTRY-LEASE",
      "failed to acquire registry read lease for " + identity.name() + "@" + identity.version(),
      stage, DiagnosticRisk::High, acquired.error.operation + ": " + acquired.error.detail,
      acquired.error.code == LocalRegistryTransactionErrorCode::Busy
        ? "a publisher is replacing the exact package identity"
        : "registry package contents cannot be read from a stable publication generation",
      {"retry after the active package publish completes"}));
    return false;
  }
  lease = std::move(acquired.lock);
  return true;
}

bool acquire_locked_registry_read_leases(
  const ::ProjectLock &lock, std::vector<std::unique_ptr<LocalRegistryPackageLock>> &leases,
  std::vector<nebula::frontend::Diagnostic> &diagnostics, nebula::frontend::DiagnosticStage stage) {
  std::set<std::string> acquired_locations;
  for (const ::LockedPackage &package : lock.packages) {
    if (package.source_kind != "registry") {
      continue;
    }
    const PackageIdentityValidationResult identity =
      validate_package_identity(package.name, package.version);
    if (!identity.ok()) {
      diagnostics.push_back(::make_cli_diag(
        Severity::Error, "NBL-CLI-DEP-REGISTRY-IDENTITY",
        "invalid locked registry package identity: " + package.name + "@" + package.version, stage,
        DiagnosticRisk::High, identity.detail,
        "registry read leasing requires a strong portable package identity"));
      return false;
    }
    const RegistryRootDerivationResult derived_root =
      derive_registry_root(package.root, *identity.value);
    if (!derived_root.ok()) {
      diagnostics.push_back(::make_cli_diag(
        Severity::Error, "NBL-CLI-REGISTRY-CONTAINMENT",
        "locked registry package root does not match its identity: " + package.name + "@" +
          package.version,
        stage, DiagnosticRisk::High, derived_root.detail,
        "registry dependency resolution refused a lockfile path substitution"));
      return false;
    }
    const std::filesystem::path &registry_root = *derived_root.value;
    const std::string key = package.name + "@" + package.version;
    const std::string location_key = normalize_path_key(registry_root) + "\n" + key;
    if (acquired_locations.insert(location_key).second) {
      std::unique_ptr<LocalRegistryPackageLock> lease;
      if (!acquire_registry_read_lease(registry_root, *identity.value, lease, diagnostics, stage)) {
        return false;
      }
      leases.push_back(std::move(lease));
    }
    std::string containment_detail;
    if (!validate_registry_identity_path(registry_root, *identity.value, containment_detail)) {
      diagnostics.push_back(::make_cli_diag(
        Severity::Error, "NBL-CLI-REGISTRY-CONTAINMENT",
        "unsafe locked registry dependency path for " + key, stage, DiagnosticRisk::High,
        containment_detail,
        "dependency resolution refused to read outside the leased registry package tree"));
      return false;
    }
  }
  return true;
}

} // namespace nebula::cli::project_detail
