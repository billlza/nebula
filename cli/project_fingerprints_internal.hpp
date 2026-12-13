#pragma once

#include "project.hpp"

#include <cstdint>
#include <filesystem>
#include <iosfwd>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace nebula::cli::project_detail {

[[nodiscard]] bool read_text_file(const std::filesystem::path &path, std::string &out);

// On success the parser and the build identity consume the very same bytes.
[[nodiscard]] bool read_source_bytes(const std::filesystem::path &path, std::string &out);

// Includes the package manifest in cache order. A traversal error in
// detail invalidates the entire collection.
[[nodiscard]] std::vector<std::filesystem::path>
collect_package_build_inputs(const ::LockedPackage &package, const ::PackageManifest &manifest,
                             std::string &detail);

struct BuildInputConflict {
  enum class Kind { ChangedSource, ConflictingSource, ConflictingInput };
  Kind kind;
  std::filesystem::path path;
  std::string detail;
};

// Verify the parsed bytes against disk and earlier observations, then order
// and deduplicate the complete input set. Discard the load on any conflict.
[[nodiscard]] std::optional<BuildInputConflict> finalize_build_inputs(::LoadedProjectInput &input,
                                                                      std::ostream &cache_seed);

// Schema v2 text checksums are compatibility values. They do not replace
// the SHA-256 identities and stable snapshots used by the build and registry.
[[nodiscard]] std::string stable_hash_string(std::string_view text);
[[nodiscard]] std::optional<std::string>
hash_project_text(const std::filesystem::path &path, std::uintmax_t limit, std::string &detail);

struct LocalFingerprints {
  std::string source;
  std::string integrity;
};

[[nodiscard]] std::optional<std::string>
fingerprint_mismatch(const ::LockedPackage &pkg, std::string_view source, std::string_view integrity);

// The caller has checked or just computed pkg.manifest_hash. Registry
// packages have a separate, bounded snapshot protocol.
[[nodiscard]] std::optional<LocalFingerprints>
local_package_fingerprints(const ::LockedPackage &pkg, const ::PackageManifest &manifest,
                           std::string &detail);

} // namespace nebula::cli::project_detail
