#pragma once

#include "project.hpp"

#include <filesystem>
#include <string>
#include <vector>

namespace nebula::cli::project_detail {

[[nodiscard]] std::vector<std::filesystem::path>
collect_package_source_files(const ::LockedPackage &package, const ::PackageManifest &manifest,
                             std::string *strict_error = nullptr,
                             bool *strict_limit_exceeded = nullptr);

} // namespace nebula::cli::project_detail
