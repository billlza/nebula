#pragma once

#include <filesystem>
#include <string>

namespace nebula::cli::project_detail {

[[nodiscard]] std::string normalize_path_key(const std::filesystem::path &path);
[[nodiscard]] std::filesystem::path absolute_normalized(const std::filesystem::path &path);
[[nodiscard]] std::filesystem::path path_dependency_root(const std::filesystem::path &path);
[[nodiscard]] bool path_is_within(const std::filesystem::path &path,
                                  const std::filesystem::path &root);

} // namespace nebula::cli::project_detail
