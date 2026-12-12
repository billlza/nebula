#pragma once

#include <filesystem>
#include <optional>
#include <string>
#include <string_view>

namespace nebula::cli {

struct PackageIdentityValidationResult;

class PackageIdentity final {
public:
  [[nodiscard]] const std::string &name() const noexcept { return name_; }
  [[nodiscard]] const std::string &version() const noexcept { return version_; }
  [[nodiscard]] std::filesystem::path registry_relative_path() const;

private:
  PackageIdentity(std::string name, std::string version);

  std::string name_;
  std::string version_;

  friend PackageIdentityValidationResult validate_package_identity(std::string_view name,
                                                                   std::string_view version);
};

struct PackageIdentityValidationResult {
  std::optional<PackageIdentity> value;
  std::string detail;

  [[nodiscard]] bool ok() const noexcept { return value.has_value() && detail.empty(); }
};

struct RegistryRootDerivationResult {
  std::optional<std::filesystem::path> value;
  std::string detail;

  [[nodiscard]] bool ok() const noexcept { return value.has_value() && detail.empty(); }
};

[[nodiscard]] PackageIdentityValidationResult validate_package_identity(std::string_view name,
                                                                        std::string_view version);

// Recovers the registry root persisted by a lockfile package path. The package
// path must end in the identity's canonical <name>/<version> suffix.
[[nodiscard]] RegistryRootDerivationResult
derive_registry_root(const std::filesystem::path &package_root, const PackageIdentity &identity);

[[nodiscard]] bool validate_package_name(std::string_view name, std::string &detail);
// Exact versions are canonical lowercase portable path identities, not a SemVer parser.
[[nodiscard]] bool validate_exact_version(std::string_view version, std::string &detail);
[[nodiscard]] bool validate_dependency_alias(std::string_view alias, std::string &detail);

} // namespace nebula::cli
