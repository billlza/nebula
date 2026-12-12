#include "../../cli/package_identity.hpp"

#include <iostream>
#include <string>
#include <string_view>
#include <vector>

namespace {

void expect(bool condition, std::string_view label, int &failures) {
  if (condition)
    return;
  std::cerr << "FAIL: " << label << '\n';
  ++failures;
}

} // namespace

int main() {
  int failures = 0;
  std::string detail;

  for (const std::string_view name : {"dep", "release_dep", "release-pkg", "a1"}) {
    expect(nebula::cli::validate_package_name(name, detail),
           "valid package name " + std::string(name), failures);
  }
  for (const std::string_view name :
       {"", ".", "..", "Upper", "a/b", "a\\b", "a%b", "con", "COM1", "a b"}) {
    expect(!nebula::cli::validate_package_name(name, detail),
           "invalid package name " + std::string(name), failures);
    expect(!detail.empty(), "invalid package name detail", failures);
  }
  const std::string nul_name("a\0b", 3U);
  expect(!nebula::cli::validate_package_name(nul_name, detail), "package name NUL", failures);
  expect(!nebula::cli::validate_package_name(std::string(129U, 'a'), detail), "package name length",
         failures);

  for (const std::string_view version : {"1", "1.0.0", "1.0.0-beta.1", "1.0.0+build_2"}) {
    expect(nebula::cli::validate_exact_version(version, detail),
           "valid package version " + std::string(version), failures);
  }
  for (const std::string_view version :
       {"", ".", "..", "-1", "1/2", "1\\2", "1%2", "1.0.0.", "1.0.0-RC1", "NUL", "COM1.txt"}) {
    expect(!nebula::cli::validate_exact_version(version, detail),
           "invalid package version " + std::string(version), failures);
    expect(!detail.empty(), "invalid package version detail", failures);
  }

  for (const std::string_view alias : {"dep", "Dep_2", "_private"}) {
    expect(nebula::cli::validate_dependency_alias(alias, detail),
           "valid dependency alias " + std::string(alias), failures);
  }
  for (const std::string_view alias : {"", "2dep", "dep-name", "dep/name", "NUL"}) {
    expect(!nebula::cli::validate_dependency_alias(alias, detail),
           "invalid dependency alias " + std::string(alias), failures);
  }

  const nebula::cli::PackageIdentityValidationResult identity =
    nebula::cli::validate_package_identity("release-pkg", "1.2.3-beta+4");
  expect(identity.ok(), "valid package identity", failures);
  if (identity.ok()) {
    expect(identity.value->registry_relative_path().generic_string() == "release-pkg/1.2.3-beta+4",
           "registry relative path", failures);

    const auto derived = nebula::cli::derive_registry_root(
      "/var/lib/nebula/registry/release-pkg/1.2.3-beta+4", *identity.value);
    expect(derived.ok() && derived.value->generic_string() == "/var/lib/nebula/registry",
           "derive persisted registry root", failures);
    expect(!nebula::cli::derive_registry_root("/var/lib/nebula/registry/other/1.2.3-beta+4",
                                              *identity.value)
              .ok(),
           "reject mismatched registry package name", failures);
    expect(!nebula::cli::derive_registry_root("/var/lib/nebula/registry/release-pkg/9.9.9",
                                              *identity.value)
              .ok(),
           "reject mismatched registry package version", failures);
    expect(!nebula::cli::derive_registry_root("release-pkg/1.2.3-beta+4", *identity.value).ok(),
           "reject relative registry package root", failures);
  }

  if (failures != 0) {
    std::cerr << failures << " package identity test(s) failed\n";
    return 1;
  }
  std::cout << "package identity tests passed\n";
  return 0;
}
