#include "local_registry_tree.hpp"

#include "local_registry_filesystem_internal.hpp"

#include <algorithm>
#include <limits>
#include <set>
#include <span>
#include <string_view>
#include <utility>

namespace nebula::cli {
namespace {

namespace fs = std::filesystem;
namespace registry_fs = local_registry_internal;

LocalRegistryTransactionErrorCode map_digest_error(FileDigestErrorCode code) {
  switch (code) {
  case FileDigestErrorCode::Symlink:
  case FileDigestErrorCode::NotRegularFile:
    return LocalRegistryTransactionErrorCode::UnsafePath;
  case FileDigestErrorCode::TooLarge:
    return LocalRegistryTransactionErrorCode::LimitExceeded;
  case FileDigestErrorCode::Unstable:
    return LocalRegistryTransactionErrorCode::ConcurrentModification;
  case FileDigestErrorCode::Missing:
  case FileDigestErrorCode::Io:
  case FileDigestErrorCode::None:
    return LocalRegistryTransactionErrorCode::Io;
  }
  return LocalRegistryTransactionErrorCode::Io;
}

bool valid_limits(const LocalRegistryTreeLimits &limits) {
  return limits.max_entries != 0U && limits.max_file_bytes != 0U &&
         limits.max_total_file_bytes != 0U && limits.max_relative_path_bytes != 0U;
}

bool inspect_plain_source_path(const fs::path &source_root, const fs::path &relative,
                               std::string &detail) {
  if (!registry_fs::inspect_plain_directory(source_root, false, detail)) {
    detail = "unsafe package source root: " + detail;
    return false;
  }
  fs::path current = source_root;
  std::size_t index = 0U;
  const std::size_t count =
    static_cast<std::size_t>(std::distance(relative.begin(), relative.end()));
  for (const fs::path &component : relative) {
    current /= component;
    ++index;
    std::error_code error;
    const fs::file_status status = fs::symlink_status(current, error);
    if (error) {
      detail =
        "failed to inspect package source path `" + current.string() + "`: " + error.message();
      return false;
    }
    if (fs::is_symlink(status)) {
      detail = "package source path is a symbolic link: " + current.string();
      return false;
    }
#if defined(_WIN32)
    std::string reparse_detail;
    if (registry_fs::path_is_reparse_point(current, reparse_detail)) {
      detail = "package source path is a reparse point: " + current.string();
      return false;
    }
#endif
    const bool final = index == count;
    if ((!final && !fs::is_directory(status)) || (final && !fs::is_regular_file(status))) {
      detail = final ? "package source path is not a regular file: " + current.string()
                     : "package source path component is not a directory: " + current.string();
      return false;
    }
  }
  detail.clear();
  return true;
}

bool ensure_plain_staging_parent(const fs::path &staging_root, const fs::path &relative,
                                 std::string &detail) {
  fs::path current = staging_root;
  for (const fs::path &component : relative.parent_path()) {
    if (component.empty() || component == ".")
      continue;
    current /= component;
    std::error_code status_error;
    const fs::file_status status = fs::symlink_status(current, status_error);
    if (status.type() == fs::file_type::not_found ||
        status_error == std::errc::no_such_file_or_directory) {
      std::error_code create_error;
      fs::create_directory(current, create_error);
      if (create_error) {
        detail = "failed to create staged package directory: " + create_error.message();
        return false;
      }
    } else if (status_error) {
      detail = "failed to inspect staged package directory: " + status_error.message();
      return false;
    }
    if (!registry_fs::inspect_plain_directory(current, false, detail)) {
      detail = "unsafe staged package directory `" + current.string() + "`: " + detail;
      return false;
    }
  }
  detail.clear();
  return true;
}

bool write_generated_file(const fs::path &staging_root, const fs::path &relative,
                          std::string_view contents, std::string &detail) {
  return registry_fs::write_new_regular_file(
    staging_root / relative, std::span<const char>(contents.data(), contents.size()), detail);
}

registry_fs::BoundedFileCopyResult
copy_source_file(const fs::path &source, const fs::path &staging_root, const fs::path &relative,
                 const FileDigest &expected, std::uintmax_t maximum_bytes) {
  return registry_fs::copy_to_new_regular_file(source, staging_root / relative, expected,
                                               maximum_bytes);
}

bool inspect_absent_staging_destination(const fs::path &path, std::string &detail) {
  std::error_code error;
  const fs::file_status status = fs::symlink_status(path, error);
  if (status.type() == fs::file_type::not_found || error == std::errc::no_such_file_or_directory) {
    detail.clear();
    return true;
  }
  if (error) {
    detail = "failed to inspect staged file destination: " + error.message();
    return false;
  }
  detail = fs::is_symlink(status) ? "staged file destination is a symbolic link"
                                  : "staged file destination already exists";
#if defined(_WIN32)
  std::string reparse_detail;
  if (registry_fs::path_is_reparse_point(path, reparse_detail))
    detail = "staged file destination is a Windows reparse point";
#endif
  return false;
}

bool validate_entry_budget(const LocalRegistryStagePlan &plan,
                           std::vector<LocalRegistrySourceFile> &sources,
                           std::vector<LocalRegistryGeneratedFile> &generated, bool &limit_exceeded,
                           std::string &detail) {
  limit_exceeded = false;
  sources = plan.source_files;
  generated = plan.generated_files;
  std::sort(sources.begin(), sources.end(), [](const auto &left, const auto &right) {
    return left.relative_path.generic_string() < right.relative_path.generic_string();
  });
  std::sort(generated.begin(), generated.end(), [](const auto &left, const auto &right) {
    return left.relative_path.generic_string() < right.relative_path.generic_string();
  });

  std::set<std::string> entries;
  std::set<std::string> files;
  auto record = [&](const fs::path &relative) {
    if (relative.generic_string().size() > plan.limits.max_relative_path_bytes) {
      detail = "registry entry path exceeds " +
               std::to_string(plan.limits.max_relative_path_bytes) + " encoded bytes";
      limit_exceeded = true;
      return false;
    }
    if (!registry_fs::inspect_relative_path(relative, plan.limits, detail))
      return false;
    const std::string file_key = relative.generic_string();
    if (!files.insert(file_key).second) {
      detail = "registry publish plan contains duplicate destination: " + file_key;
      return false;
    }
    fs::path prefix;
    for (const fs::path &component : relative) {
      prefix /= component;
      entries.insert(prefix.generic_string());
    }
    if (entries.size() > plan.limits.max_entries) {
      detail =
        "registry publish exceeds the " + std::to_string(plan.limits.max_entries) + " entry limit";
      limit_exceeded = true;
      return false;
    }
    return true;
  };
  for (const LocalRegistrySourceFile &source : sources) {
    if (!record(source.relative_path))
      return false;
  }
  for (const LocalRegistryGeneratedFile &file : generated) {
    if (!record(file.relative_path))
      return false;
  }
  detail.clear();
  return true;
}

LocalRegistryTreeSnapshotResult fail(LocalRegistryTransactionErrorCode code, std::string operation,
                                     fs::path path, std::string detail) {
  LocalRegistryTreeSnapshotResult result;
  result.error =
    registry_fs::make_error(code, std::move(operation), std::move(path), std::move(detail));
  return result;
}

} // namespace

LocalRegistryTreeSnapshotResult
snapshot_local_registry_tree(const fs::path &root, const LocalRegistryTreeLimits &limits) {
  if (!valid_limits(limits)) {
    return fail(LocalRegistryTransactionErrorCode::InvalidPlan, "validate registry tree limits",
                root, "registry tree limits must all be positive");
  }
  std::string detail;
  if (!registry_fs::inspect_plain_directory(root, false, detail)) {
    return fail(LocalRegistryTransactionErrorCode::UnsafePath, "inspect registry package tree",
                root, std::move(detail));
  }

  std::error_code iteration_error;
  fs::recursive_directory_iterator iterator(root, fs::directory_options::none, iteration_error);
  const fs::recursive_directory_iterator end;
  std::size_t entries = 0U;
  while (!iteration_error && iterator != end) {
    const fs::path entry_path = iterator->path();
    const fs::path relative = entry_path.lexically_relative(root);
    if (!registry_fs::inspect_relative_path(relative, limits, detail)) {
      return fail(LocalRegistryTransactionErrorCode::LimitExceeded,
                  "validate registry package path", entry_path, std::move(detail));
    }
    std::error_code status_error;
    const fs::file_status status = fs::symlink_status(entry_path, status_error);
    if (status_error) {
      return fail(LocalRegistryTransactionErrorCode::Io, "inspect registry package entry",
                  entry_path, status_error.message());
    }
    if (fs::is_symlink(status)) {
      return fail(LocalRegistryTransactionErrorCode::UnsafePath, "inspect registry package entry",
                  entry_path, "registry package tree contains a symbolic link");
    }
#if defined(_WIN32)
    if (registry_fs::path_is_reparse_point(entry_path, detail)) {
      return fail(LocalRegistryTransactionErrorCode::UnsafePath, "inspect registry package entry",
                  entry_path, "registry package tree contains a reparse point");
    }
#endif
    if (!fs::is_directory(status) && !fs::is_regular_file(status)) {
      return fail(LocalRegistryTransactionErrorCode::UnsafePath, "inspect registry package entry",
                  entry_path, "registry package tree contains a special file");
    }
    if (++entries > limits.max_entries) {
      return fail(
        LocalRegistryTransactionErrorCode::LimitExceeded, "enumerate registry package tree", root,
        "registry package tree exceeds the " + std::to_string(limits.max_entries) + " entry limit");
    }
    iterator.increment(iteration_error);
  }
  if (iteration_error) {
    return fail(LocalRegistryTransactionErrorCode::Io, "enumerate registry package tree", root,
                iteration_error.message());
  }

  DirectoryTreeSnapshotLimits digest_limits;
  digest_limits.max_entries = limits.max_entries;
  digest_limits.max_encoded_path_bytes =
    limits.max_entries > std::numeric_limits<std::size_t>::max() / limits.max_relative_path_bytes
      ? std::numeric_limits<std::size_t>::max()
      : limits.max_entries * limits.max_relative_path_bytes;
  digest_limits.max_file_bytes = limits.max_file_bytes;
  digest_limits.max_total_file_bytes = limits.max_total_file_bytes;
  DirectoryTreeSnapshotResult snapshot = snapshot_directory_tree(root, digest_limits);
  if (!snapshot.ok()) {
    return fail(map_digest_error(snapshot.error), "snapshot registry package tree", root,
                std::move(snapshot.detail));
  }
  LocalRegistryTreeSnapshotResult result;
  result.value = std::move(*snapshot.value);
  return result;
}

LocalRegistryTreeSnapshotResult stage_local_registry_tree(const LocalRegistryStagePlan &plan,
                                                          const fs::path &staging_root) {
  if (!valid_limits(plan.limits) || plan.source_root.empty() || !plan.source_root.is_absolute()) {
    return fail(LocalRegistryTransactionErrorCode::InvalidPlan, "validate registry staging plan",
                plan.source_root,
                "source root must be absolute and all snapshot limits must be positive");
  }
  std::string detail;
  if (!registry_fs::inspect_plain_directory(staging_root, false, detail)) {
    return fail(LocalRegistryTransactionErrorCode::UnsafePath, "inspect registry staging root",
                staging_root, std::move(detail));
  }
  std::vector<LocalRegistrySourceFile> sources;
  std::vector<LocalRegistryGeneratedFile> generated;
  bool entry_limit_exceeded = false;
  if (!validate_entry_budget(plan, sources, generated, entry_limit_exceeded, detail)) {
    return fail(entry_limit_exceeded ? LocalRegistryTransactionErrorCode::LimitExceeded
                                     : LocalRegistryTransactionErrorCode::InvalidPlan,
                "validate registry publish entries", plan.source_root, std::move(detail));
  }

  std::uintmax_t total_bytes = 0U;
  for (const LocalRegistrySourceFile &source : sources) {
    if (!inspect_plain_source_path(plan.source_root, source.relative_path, detail)) {
      return fail(LocalRegistryTransactionErrorCode::UnsafePath, "validate package source file",
                  source.source_path, std::move(detail));
    }
    std::error_code source_error;
    const fs::path supplied = fs::absolute(source.source_path, source_error).lexically_normal();
    const fs::path expected = (plan.source_root / source.relative_path).lexically_normal();
    if (source_error || supplied != expected) {
      return fail(LocalRegistryTransactionErrorCode::InvalidPlan, "validate package source mapping",
                  source.source_path,
                  "source path does not match its contained relative destination");
    }
    const std::uintmax_t remaining = total_bytes <= plan.limits.max_total_file_bytes
                                       ? plan.limits.max_total_file_bytes - total_bytes
                                       : 0U;
    const std::uintmax_t file_limit = std::min(plan.limits.max_file_bytes, remaining);
    FileDigestResult before = sha256_file(source.source_path, file_limit);
    if (!before.ok()) {
      return fail(map_digest_error(before.error), "snapshot package source file",
                  source.source_path, std::move(before.detail));
    }
    if (before.value->size > remaining) {
      return fail(LocalRegistryTransactionErrorCode::LimitExceeded, "snapshot package source tree",
                  source.source_path, "package source tree exceeds the total content limit");
    }
    const fs::path destination = staging_root / source.relative_path;
    if (!ensure_plain_staging_parent(staging_root, source.relative_path, detail) ||
        !inspect_absent_staging_destination(destination, detail)) {
      return fail(LocalRegistryTransactionErrorCode::UnsafePath,
                  "validate staged package destination", destination, std::move(detail));
    }
    registry_fs::BoundedFileCopyResult copied_source = copy_source_file(
      source.source_path, staging_root, source.relative_path, *before.value, file_limit);
    if (!copied_source.ok()) {
      return fail(copied_source.code, "copy package source snapshot", source.source_path,
                  std::move(copied_source.detail));
    }
    FileDigestResult copied = sha256_file(destination, plan.limits.max_file_bytes);
    FileDigestResult after = sha256_file(source.source_path, file_limit);
    if (!copied.ok()) {
      return fail(map_digest_error(copied.error), "verify copied package destination", destination,
                  std::move(copied.detail));
    }
    if (!after.ok()) {
      return fail(map_digest_error(after.error), "recheck copied package source",
                  source.source_path, std::move(after.detail));
    }
    if (*copied.value != *before.value || *after.value != *before.value) {
      return fail(LocalRegistryTransactionErrorCode::ConcurrentModification,
                  "verify copied package source snapshot", source.source_path,
                  "package source changed while its snapshot was copied");
    }
    total_bytes += before.value->size;
  }

  for (const LocalRegistryGeneratedFile &file : generated) {
    if (file.contents.size() > plan.limits.max_file_bytes ||
        total_bytes > plan.limits.max_total_file_bytes ||
        file.contents.size() > plan.limits.max_total_file_bytes - total_bytes) {
      return fail(LocalRegistryTransactionErrorCode::LimitExceeded, "stage generated registry file",
                  staging_root / file.relative_path,
                  "generated registry files exceed the per-file or total content limit");
    }
    const fs::path destination = staging_root / file.relative_path;
    if (!ensure_plain_staging_parent(staging_root, file.relative_path, detail) ||
        !inspect_absent_staging_destination(destination, detail)) {
      return fail(LocalRegistryTransactionErrorCode::UnsafePath,
                  "validate generated registry destination", destination, std::move(detail));
    }
    if (!write_generated_file(staging_root, file.relative_path, file.contents, detail)) {
      return fail(LocalRegistryTransactionErrorCode::Io, "write generated registry file",
                  destination, std::move(detail));
    }
    const std::string expected_sha = sha256_hex(std::span<const std::uint8_t>(
      reinterpret_cast<const std::uint8_t *>(file.contents.data()), file.contents.size()));
    FileDigestResult written = sha256_file(destination, plan.limits.max_file_bytes);
    if (!written.ok() || written.value->size != file.contents.size() ||
        written.value->sha256 != expected_sha) {
      detail = written.ok() ? "generated registry file changed after writing" : written.detail;
      return fail(LocalRegistryTransactionErrorCode::ConcurrentModification,
                  "verify generated registry file", destination, std::move(detail));
    }
    total_bytes += file.contents.size();
  }
  return snapshot_local_registry_tree(staging_root, plan.limits);
}

} // namespace nebula::cli
