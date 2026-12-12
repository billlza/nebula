#include "cli/artifact_digest.hpp"
#include "cli/project_path_identity_internal.hpp"

#include <array>
#include <filesystem>
#include <iostream>
#include <stdexcept>

namespace {
namespace fs = std::filesystem;
using nebula::cli::project_detail::path_is_within;

void require(bool ok, const char *message) {
  if (!ok)
    throw std::runtime_error(message);
}

void test_containment(const fs::path &root) {
  const auto pkg = root / "pkg";
  fs::create_directory(pkg);
  fs::create_directory(root / "pkg-other");
  require(path_is_within(pkg, pkg), "root must contain itself");
  require(path_is_within(pkg / "src" / "generated.hpp", pkg), "missing leaf under package");
  require(!path_is_within(root / "pkg-other", pkg), "sibling sharing the package prefix");
  require(!path_is_within(pkg / "src" / ".." / ".." / "file", pkg), "parent traversal");
#if defined(_WIN32)
  require(!path_is_within("D:/src/input.nb", "C:/src"), "unrelated volume roots");
#else
  fs::create_directory_symlink(root / "pkg-other", pkg / "other");
  fs::create_directory_symlink(pkg, root / "alias");
  require(!path_is_within(pkg / "other" / "input.nb", pkg), "outside directory link");
  require(path_is_within(root / "alias" / "input.nb", pkg), "canonical root alias");
  fs::create_directory_symlink("loop", pkg / "loop");
  require(!path_is_within(pkg / "loop" / "input.nb", pkg), "unresolvable ancestor");
#endif
}

void test_digest() {
  nebula::cli::Sha256Digest digest;
  std::array<std::uint8_t, 1000> bytes{};
  bytes.fill('a');
  for (int i = 0; i < 1000; ++i)
    digest.update(bytes);
  require(digest.finish_hex() ==
              "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0",
          "million-a SHA-256 vector");
  bool rejected = false;
  try {
    digest.update({});
  } catch (const std::logic_error &) {
    rejected = true;
  }
  require(rejected, "post-finalization updates must fail");
  try {
    (void)digest.finish_hex();
  } catch (const std::logic_error &) {
    return;
  }
  throw std::runtime_error("repeated finalization must fail");
}
} // namespace

int main() {
  test_digest();
  for (unsigned attempt = 0; attempt < 128; ++attempt) {
    const auto root = fs::temp_directory_path() / ("nebula-inputs-" + std::to_string(attempt));
    if (!fs::create_directory(root))
      continue;
    try {
      test_containment(root);
    } catch (const std::exception &error) {
      std::cerr << error.what() << '\n';
      fs::remove_all(root);
      return 1;
    }
    fs::remove_all(root);
    return 0;
  }
  std::cerr << "could not create a fresh project input directory\n";
  return 1;
}
