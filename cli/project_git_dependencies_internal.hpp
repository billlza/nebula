#pragma once

#include "project.hpp"

#include <filesystem>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace nebula::cli::project_detail {

[[nodiscard]] bool validate_git_manifest_value(std::string_view value, std::string_view role,
                                               bool allow_empty, std::string &detail);

[[nodiscard]] std::optional<std::string>
git_head_revision(const std::filesystem::path &repository_root, std::string &failure);

[[nodiscard]] std::filesystem::path lockfile_cache_root(const std::filesystem::path &manifest_path);

[[nodiscard]] bool ensure_git_checkout(const ::ManifestDependency &dependency,
                                       const std::filesystem::path &checkout_root,
                                       std::vector<nebula::frontend::Diagnostic> &diagnostics,
                                       nebula::frontend::DiagnosticStage stage, bool refresh);

[[nodiscard]] bool
restore_missing_locked_git_checkouts(::ProjectLock &lock,
                                     std::vector<nebula::frontend::Diagnostic> &diagnostics,
                                     nebula::frontend::DiagnosticStage stage);

} // namespace nebula::cli::project_detail
