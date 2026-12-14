#include "cli/package_identity.hpp"

#include <algorithm>
#include <array>
#include <cctype>
#include <utility>

namespace nebula::cli {
namespace {

constexpr std::size_t kMaximumIdentityBytes = 128U;

bool is_ascii_lower_or_digit(char value) {
  return (value >= 'a' && value <= 'z') || (value >= '0' && value <= '9');
}

bool is_ascii_alpha(char value) {
  return (value >= 'A' && value <= 'Z') || (value >= 'a' && value <= 'z');
}

bool is_ascii_alphanumeric(char value) {
  return is_ascii_alpha(value) || (value >= '0' && value <= '9');
}

std::string ascii_upper(std::string_view value) {
  std::string result(value);
  std::transform(result.begin(), result.end(), result.begin(),
                 [](unsigned char byte) { return static_cast<char>(std::toupper(byte)); });
  return result;
}

bool is_windows_device_component(std::string_view value) {
  const std::size_t dot = value.find('.');
  const std::string base = ascii_upper(value.substr(0U, dot));
  constexpr std::array<std::string_view, 4U> fixed = {"CON", "PRN", "AUX", "NUL"};
  if (std::find(fixed.begin(), fixed.end(), base) != fixed.end())
    return true;
  if (base.size() != 4U)
    return false;
  const bool numbered_device = base.starts_with("COM") || base.starts_with("LPT");
  return numbered_device && base[3] >= '1' && base[3] <= '9';
}

bool validate_length_and_device_name(std::string_view value, std::string_view role,
                                     std::string &detail) {
  detail.clear();
  if (value.empty()) {
    detail = std::string(role) + " must not be empty";
    return false;
  }
  if (value.size() > kMaximumIdentityBytes) {
    detail = std::string(role) + " exceeds 128 ASCII bytes";
    return false;
  }
  if (is_windows_device_component(value)) {
    detail = std::string(role) + " is a reserved Windows device name";
    return false;
  }
  return true;
}

} // namespace

PackageIdentity::PackageIdentity(std::string name, std::string version)
    : name_(std::move(name)), version_(std::move(version)) {}

std::filesystem::path PackageIdentity::registry_relative_path() const {
  return std::filesystem::path(name_) / version_;
}

bool validate_package_name(std::string_view name, std::string &detail) {
  if (!validate_length_and_device_name(name, "package name", detail))
    return false;
  if (!is_ascii_lower_or_digit(name.front())) {
    detail = "package name must begin with a lowercase ASCII letter or digit";
    return false;
  }
  for (const char value : name) {
    if (is_ascii_lower_or_digit(value) || value == '_' || value == '-')
      continue;
    detail =
      "package name may contain only lowercase ASCII letters, digits, underscore, and hyphen";
    return false;
  }
  return true;
}

bool validate_exact_version(std::string_view version, std::string &detail) {
  if (!validate_length_and_device_name(version, "package version", detail))
    return false;
  if (!is_ascii_lower_or_digit(version.front())) {
    detail = "package version must begin with a lowercase ASCII letter or digit";
    return false;
  }
  for (const char value : version) {
    if (is_ascii_lower_or_digit(value) || value == '.' || value == '_' || value == '+' ||
        value == '-') {
      continue;
    }
    detail = "package version may contain only lowercase ASCII letters, digits, dot, underscore, "
             "plus, and hyphen";
    return false;
  }
  if (version.back() == '.') {
    detail = "package version must not end with a dot";
    return false;
  }
  return true;
}

bool validate_dependency_alias(std::string_view alias, std::string &detail) {
  if (!validate_length_and_device_name(alias, "dependency alias", detail))
    return false;
  if (!is_ascii_alpha(alias.front()) && alias.front() != '_') {
    detail = "dependency alias must begin with an ASCII letter or underscore";
    return false;
  }
  for (const char value : alias) {
    if (is_ascii_alphanumeric(value) || value == '_')
      continue;
    detail = "dependency alias may contain only ASCII letters, digits, and underscore";
    return false;
  }
  return true;
}

PackageIdentityValidationResult validate_package_identity(std::string_view name,
                                                          std::string_view version) {
  PackageIdentityValidationResult result;
  if (!validate_package_name(name, result.detail) ||
      !validate_exact_version(version, result.detail))
    return result;
  result.value = PackageIdentity(std::string(name), std::string(version));
  return result;
}

RegistryRootDerivationResult derive_registry_root(const std::filesystem::path &package_root,
                                                  const PackageIdentity &identity) {
  RegistryRootDerivationResult result;
  const std::filesystem::path normalized = package_root.lexically_normal();
  if (normalized.empty() || !normalized.is_absolute()) {
    result.detail = "locked registry package root must be an absolute path";
    return result;
  }
  const std::filesystem::path package_parent = normalized.parent_path();
  if (normalized.filename().generic_string() != identity.version() ||
      package_parent.filename().generic_string() != identity.name()) {
    result.detail = "locked registry package root does not end in the exact package identity";
    return result;
  }
  const std::filesystem::path registry_root = package_parent.parent_path();
  if (registry_root.empty() || !registry_root.is_absolute() ||
      (registry_root / identity.registry_relative_path()).lexically_normal() != normalized) {
    result.detail = "locked registry package root cannot derive an absolute registry root";
    return result;
  }
  result.value = registry_root;
  return result;
}

} // namespace nebula::cli
