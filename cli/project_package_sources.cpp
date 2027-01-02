#include "cli/project_package_sources_internal.hpp"

#include "cli/local_registry_types.hpp"
#include "cli/private_execution_names.hpp"
#include "cli/project_path_identity_internal.hpp"

#include <map>
#include <set>
#include <system_error>
#include <utility>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace nebula::cli::project_detail {
namespace {

bool is_tracked_package_source(const std::filesystem::path &path) {
  const std::string extension = path.extension().string();
  return extension == ".nb" || extension == ".c" || extension == ".cc" || extension == ".cpp" ||
         extension == ".cxx" || extension == ".h" || extension == ".hh" || extension == ".hpp" ||
         extension == ".hxx";
}

fs::path source_root_for_package(const LockedPackage& pkg) {
  return pkg.src_dir.empty() ? pkg.root : (pkg.root / pkg.src_dir);
}

fs::path module_relative_path(std::string_view module_name) {
  fs::path rel;
  std::string current;
  for (char ch : module_name) {
    if (ch == '.') {
      if (!current.empty()) {
        rel /= current;
        current.clear();
      }
    } else {
      current.push_back(ch);
    }
  }
  if (!current.empty()) rel /= current;
  rel += ".nb";
  return rel;
}

} // namespace

std::optional<fs::path> resolve_std_module_file(const fs::path& std_root, std::string_view module_name) {
  if (std_root.empty()) return std::nullopt;
  const fs::path rel = module_relative_path(module_name);
  const fs::path candidate = std_root / rel;
  if (!fs::exists(candidate)) return std::nullopt;
  return absolute_normalized(candidate);
}

std::string module_name_from_path(const LockedPackage& pkg, const fs::path& file) {
  const fs::path src_root = source_root_for_package(pkg);
  std::error_code ec;
  fs::path rel = fs::relative(file, src_root, ec);
  if (ec) rel = file.filename();
  rel.replace_extension();

  std::string out;
  for (const auto& part : rel) {
    const std::string piece = part.string();
    if (piece.empty() || piece == ".") continue;
    if (!out.empty()) out.push_back('.');
    out += piece;
  }
  return out.empty() ? file.stem().string() : out;
}

std::optional<fs::path> resolve_module_file(const LockedPackage& pkg,
                                            const fs::path& from_dir,
                                            std::string_view module_name) {
  const fs::path rel = module_relative_path(module_name);

  std::vector<fs::path> roots;
  roots.push_back(source_root_for_package(pkg));
  roots.push_back(from_dir);
  roots.push_back(pkg.root);

  std::set<std::string> seen;
  for (const auto& root : roots) {
    const fs::path candidate = root / rel;
    const std::string key = normalize_path_key(candidate);
    if (!seen.insert(key).second) continue;
    if (fs::exists(candidate)) return candidate;
  }
  return std::nullopt;
}

std::vector<std::filesystem::path> collect_package_source_files(const ::LockedPackage &package,
                                                                const ::PackageManifest &manifest,
                                                                std::string *strict_error,
                                                                bool *strict_limit_exceeded) {
  // The lock format orders normalized paths by their generic spelling.
  // Use the same key for deduplication and ordering, computing it only once.
  std::map<std::string, fs::path> ordered;
  std::set<std::string> strictly_inspected;
  const LocalRegistryTreeLimits publish_limits;
  std::uintmax_t strict_total_bytes = 0U;
  if (strict_limit_exceeded != nullptr) {
    *strict_limit_exceeded = false;
  }
  auto record_error = [&](std::string detail) {
    if (strict_error != nullptr && strict_error->empty()) {
      *strict_error = std::move(detail);
    }
  };
  auto record_limit_error = [&](std::string detail) {
    if (strict_limit_exceeded != nullptr) {
      *strict_limit_exceeded = true;
    }
    record_error(std::move(detail));
  };
  auto inspect_publish_bounds = [&](const std::filesystem::path &candidate,
                                    const std::filesystem::file_status &status) {
    if (strict_error == nullptr) {
      return true;
    }
#if defined(_WIN32)
    const DWORD attributes = ::GetFileAttributesW(candidate.c_str());
    if (attributes == INVALID_FILE_ATTRIBUTES) {
      record_error("failed to inspect package source-tree Windows attributes: " +
                   candidate.string());
      return false;
    }
    if ((attributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0U) {
      record_error("package source tree contains a Windows reparse point: " + candidate.string());
      return false;
    }
#endif
    std::error_code absolute_error;
    const std::filesystem::path absolute =
      std::filesystem::absolute(candidate, absolute_error).lexically_normal();
    std::error_code root_error;
    const std::filesystem::path absolute_root =
      std::filesystem::absolute(package.root, root_error).lexically_normal();
    if (absolute_error || root_error) {
      record_error("failed to normalize package source-tree entry: " + candidate.string());
      return false;
    }
    const std::filesystem::path relative = absolute.lexically_relative(absolute_root);
    if (relative.empty()) {
      record_error("package source-tree entry could not be mapped below the package root: " +
                   candidate.string());
      return false;
    }
    if (relative == ".") {
      return true;
    }
    bool unsafe_relative = relative.is_absolute();
    for (const std::filesystem::path &component : relative) {
      if (component == "..") {
        unsafe_relative = true;
        break;
      }
    }
    if (unsafe_relative) {
      record_error("package source-tree entry has an unsafe path: " + candidate.string());
      return false;
    }
    if (relative.generic_string().size() > publish_limits.max_relative_path_bytes) {
      record_limit_error("package source-tree entry exceeds the 1024-byte path limit: " +
                         candidate.string());
      return false;
    }
    if (!strictly_inspected.insert(absolute.generic_string()).second) {
      return true;
    }
    if (strictly_inspected.size() > publish_limits.max_entries) {
      record_limit_error("package source tree exceeds 10000 entries");
      return false;
    }
    if (!std::filesystem::is_regular_file(status)) {
      return true;
    }
    std::error_code size_error;
    const std::uintmax_t size = std::filesystem::file_size(candidate, size_error);
    if (size_error) {
      record_error("failed to size package source-tree file " + candidate.string() + ": " +
                   size_error.message());
      return false;
    }
    if (size > publish_limits.max_file_bytes) {
      record_limit_error("package source-tree file exceeds the 64 MiB per-file limit: " +
                         candidate.string());
      return false;
    }
    if (strict_total_bytes > publish_limits.max_total_file_bytes ||
        size > publish_limits.max_total_file_bytes - strict_total_bytes) {
      record_limit_error("package source tree exceeds the 256 MiB total-file limit");
      return false;
    }
    strict_total_bytes += size;
    return true;
  };
  auto add_file = [&](const std::filesystem::path &candidate) {
    std::error_code error;
    const std::filesystem::file_status status = std::filesystem::symlink_status(candidate, error);
    const bool regular =
      strict_error == nullptr
        ? (!error && std::filesystem::is_regular_file(candidate, error) && !error)
        : (!error && std::filesystem::is_regular_file(status));
    if (!regular) {
      if (error) {
        record_error("failed to inspect package build input " + candidate.string() + ": " +
                     error.message());
      } else if (std::filesystem::is_symlink(status)) {
        record_error("package build input is a symbolic link: " + candidate.string());
      } else {
        record_error("package build input is not a regular file: " + candidate.string());
      }
      return;
    }
    if (!inspect_publish_bounds(candidate, status)) {
      return;
    }
    if (strict_error &&
        lease_detail::private_execution_filename(candidate.filename().generic_string())) {
      record_error("package contains a private execution file: " + candidate.string());
      return;
    }
    std::filesystem::path normalized =
      std::filesystem::absolute(candidate, error).lexically_normal();
    if (error) {
      record_error("failed to normalize package build input " + candidate.string() + ": " +
                   error.message());
      return;
    }
    ordered.try_emplace(normalized.generic_string(), std::move(normalized));
  };
  auto add_directory = [&](const std::filesystem::path &directory,
                           bool include_all_regular_files = false) {
    std::error_code directory_error;
    const std::filesystem::file_status root_status =
      std::filesystem::symlink_status(directory, directory_error);
    const bool is_directory =
      strict_error == nullptr
        ? (!directory_error && std::filesystem::is_directory(directory, directory_error) &&
           !directory_error)
        : (!directory_error && std::filesystem::is_directory(root_status));
    if (!is_directory) {
      if (directory_error) {
        record_error("failed to inspect package source directory " + directory.string() + ": " +
                     directory_error.message());
      } else if (std::filesystem::is_symlink(root_status)) {
        record_error("package source directory is a symbolic link: " + directory.string());
      } else {
        record_error("package source directory is not a directory: " + directory.string());
      }
      return;
    }
    if (!inspect_publish_bounds(directory, root_status)) {
      return;
    }
    std::filesystem::recursive_directory_iterator iterator(
      directory, std::filesystem::directory_options::none, directory_error);
    const std::filesystem::recursive_directory_iterator end;
    while (!directory_error && iterator != end) {
      const std::filesystem::path entry_path = iterator->path();
      const std::filesystem::file_status entry_status =
        std::filesystem::symlink_status(entry_path, directory_error);
      if (directory_error) {
        break;
      }
      if (!inspect_publish_bounds(entry_path, entry_status)) {
        return;
      }
      if (std::filesystem::is_symlink(entry_status)) {
        if (strict_error != nullptr) {
          record_error("package build-input tree contains a symbolic link or reparse point: " +
                       entry_path.string());
          return;
        }
        std::error_code regular_error;
        if (std::filesystem::is_regular_file(entry_path, regular_error) && !regular_error &&
            (include_all_regular_files || is_tracked_package_source(entry_path))) {
          add_file(entry_path);
        }
      } else if (std::filesystem::is_regular_file(entry_status) &&
                 (include_all_regular_files || is_tracked_package_source(entry_path))) {
        add_file(entry_path);
        if (strict_error != nullptr && !strict_error->empty()) {
          return;
        }
      } else if (strict_error != nullptr && !std::filesystem::is_directory(entry_status) &&
                 !std::filesystem::is_regular_file(entry_status)) {
        record_error("package build-input tree contains a special file: " + entry_path.string());
        return;
      }
      iterator.increment(directory_error);
    }
    if (directory_error) {
      record_error("failed while enumerating package source directory " + directory.string() +
                   ": " + directory_error.message());
    }
  };

  const std::filesystem::path source_root =
    manifest.src_dir.empty() ? package.root : (package.root / manifest.src_dir);
  add_directory(source_root);
  add_file(package.root / manifest.entry);
  for (const std::filesystem::path &relative : manifest.host_cxx) {
    add_file(package.root / relative);
  }
  for (const std::filesystem::path &relative : manifest.native.c_sources) {
    add_file(package.root / relative);
  }
  for (const std::filesystem::path &relative : manifest.native.cxx_sources) {
    add_file(package.root / relative);
  }
  for (const std::filesystem::path &relative : manifest.native.include_dirs) {
    add_directory(package.root / relative, true);
  }
  for (const NativeSourceSpec &source : manifest.native.sources) {
    add_file(package.root / source.path);
    for (const std::filesystem::path &relative : source.include_dirs) {
      add_directory(package.root / relative, true);
    }
  }
  for (const NativeGeneratedHeaderConfig &header : manifest.native.generated_headers) {
    add_file(package.root / header.template_path);
  }

  std::vector<fs::path> files;
  files.reserve(ordered.size());
  for (auto& entry : ordered) files.push_back(std::move(entry.second));
  return files;
}

} // namespace nebula::cli::project_detail
