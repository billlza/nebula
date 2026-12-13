#pragma once

#include "project.hpp"

#include <filesystem>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace nebula::cli::project_detail {

[[nodiscard]] std::vector<std::filesystem::path>
collect_package_source_files(const ::LockedPackage &package, const ::PackageManifest &manifest,
                             std::string *strict_error = nullptr,
                             bool *strict_limit_exceeded = nullptr);

[[nodiscard]] std::string module_name_from_path(const ::LockedPackage& package,
                                                const std::filesystem::path& file);
[[nodiscard]] std::optional<std::filesystem::path> resolve_std_module_file(
    const std::filesystem::path& root, std::string_view name);
[[nodiscard]] std::optional<std::filesystem::path> resolve_module_file(
    const ::LockedPackage& package, const std::filesystem::path& from_dir, std::string_view name);

} // namespace nebula::cli::project_detail
