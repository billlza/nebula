#include "cli/project_path_identity_internal.hpp"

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

std::filesystem::path path_dependency_root(const std::filesystem::path &path) {
  auto root = std::filesystem::absolute(path);
#if defined(_WIN32)
  // Normal Win32 paths resolve dot segments before opening a file. Avoid
  // accumulating them at every package boundary. Device and verbatim paths
  // have different rules, as do POSIX paths that traverse directory links.
  const auto &text = root.native();
  if (!text.starts_with(LR"(\\?\)") && !text.starts_with(LR"(\\.\)"))
    return root.lexically_normal();
#endif
  return root;
}

bool path_is_within(const std::filesystem::path &path, const std::filesystem::path &root) {
  // relative() already weakly canonicalizes both operands. Resolve relative
  // spellings against the working directory first, including missing leaves.
  std::error_code error;
  const auto absolute_path = std::filesystem::absolute(path, error);
  if (error)
    return false;
  const auto absolute_root = std::filesystem::absolute(root, error);
  if (error)
    return false;
  const auto relative = std::filesystem::relative(absolute_path, absolute_root, error);
  // Equal paths produce ".". Empty means there is no relative representation.
  if (error || relative.empty())
    return false;
  for (const std::filesystem::path &component : relative) {
    if (component == "..") {
      return false;
    }
  }
  return true;
}

} // namespace nebula::cli::project_detail
