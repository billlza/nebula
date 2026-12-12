#include "project_path_identity_internal.hpp"

#include <system_error>

namespace nebula::cli::project_detail {

std::string normalize_path_key(const std::filesystem::path &path) {
  std::error_code error;
  const std::filesystem::path canonical = std::filesystem::weakly_canonical(path, error);
  return (error ? path.lexically_normal() : canonical.lexically_normal()).string();
}

std::filesystem::path absolute_normalized(const std::filesystem::path &path) {
  std::error_code error;
  const std::filesystem::path canonical = std::filesystem::weakly_canonical(path, error);
  return (error ? std::filesystem::absolute(path) : canonical).lexically_normal();
}

bool path_is_within(const std::filesystem::path &path, const std::filesystem::path &root) {
  const std::filesystem::path normalized_path = absolute_normalized(path);
  const std::filesystem::path normalized_root = absolute_normalized(root);
  std::error_code error;
  const std::filesystem::path relative =
    std::filesystem::relative(normalized_path, normalized_root, error);
  if (error) {
    return false;
  }
  if (relative.empty()) {
    return true;
  }
  for (const std::filesystem::path &component : relative) {
    if (component == "..") {
      return false;
    }
  }
  return true;
}

} // namespace nebula::cli::project_detail
