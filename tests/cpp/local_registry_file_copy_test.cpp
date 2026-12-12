#include "../../cli/artifact_digest.hpp"
#include "../../cli/local_registry_filesystem_internal.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cstddef>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <system_error>

#if !defined(_WIN32)
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace {

namespace fs = std::filesystem;
namespace registry_fs = nebula::cli::local_registry_internal;
using nebula::cli::FileDigest;
using nebula::cli::LocalRegistryTransactionErrorCode;

void expect(bool condition, std::string_view label, int &failures) {
  if (condition)
    return;
  std::cerr << "FAIL: " << label << '\n';
  ++failures;
}

bool write_pattern_file(const fs::path &path, std::size_t size, unsigned seed,
                        bool append = false) {
  std::ofstream output(path, std::ios::binary | (append ? std::ios::app : std::ios::trunc));
  if (!output)
    return false;
  std::array<char, 32U * 1024U> buffer{};
  std::size_t written = 0U;
  while (written < size) {
    const std::size_t count = std::min(buffer.size(), size - written);
    for (std::size_t index = 0U; index < count; ++index) {
      const auto value = (written + index) * 131U + seed * 17U;
      buffer[index] = static_cast<char>(value % 251U);
    }
    output.write(buffer.data(), static_cast<std::streamsize>(count));
    if (!output)
      return false;
    written += count;
  }
  output.close();
  return static_cast<bool>(output);
}

FileDigest require_digest(const fs::path &path) {
  auto result = nebula::cli::sha256_file(path, 4U * 1024U * 1024U);
  if (!result.ok())
    throw std::runtime_error("could not digest fixture `" + path.string() + "`: " + result.detail);
  return *result.value;
}

void expect_code(const registry_fs::BoundedFileCopyResult &result,
                 LocalRegistryTransactionErrorCode expected, std::string_view label,
                 int &failures) {
  expect(!result.ok() && result.code == expected && !result.detail.empty(), label, failures);
}

} // namespace

int main() {
  int failures = 0;
  const fs::path root =
    fs::temp_directory_path() /
    ("nebula-local-registry-file-copy-" +
     std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
  std::error_code error;
  fs::create_directories(root, error);
  if (error) {
    std::cerr << "FAIL: create fixture root: " << error.message() << '\n';
    return 1;
  }

  try {
    constexpr std::size_t kLargeSize = 3U * 64U * 1024U + 127U;
    const fs::path large_source = root / "large-source.bin";
    const fs::path large_copy = root / "large-copy.bin";
    expect(write_pattern_file(large_source, kLargeSize, 1U), "write multi-chunk source", failures);
    const FileDigest large_expected = require_digest(large_source);
    const auto copied =
      registry_fs::copy_to_new_regular_file(large_source, large_copy, large_expected, kLargeSize);
    expect(copied.ok(), "stream a source larger than the native copy chunk", failures);
    expect(require_digest(large_copy) == large_expected, "multi-chunk copy preserves digest",
           failures);

    const auto too_small = registry_fs::copy_to_new_regular_file(
      large_source, root / "limit-copy.bin", large_expected, large_expected.size - 1U);
    expect_code(too_small, LocalRegistryTransactionErrorCode::LimitExceeded,
                "expected source size above copy budget is a limit error", failures);

    const fs::path growing_source = root / "growing-source.bin";
    expect(write_pattern_file(growing_source, 8192U, 2U), "write growing source", failures);
    const FileDigest before_growth = require_digest(growing_source);
    expect(write_pattern_file(growing_source, 1U, 3U, true), "grow source after first digest",
           failures);
    const auto concurrent_growth = registry_fs::copy_to_new_regular_file(
      growing_source, root / "growth-copy.bin", before_growth, before_growth.size + 1024U);
    expect_code(concurrent_growth, LocalRegistryTransactionErrorCode::ConcurrentModification,
                "post-digest growth within budget is concurrent modification", failures);
    const auto bounded_growth = registry_fs::copy_to_new_regular_file(
      growing_source, root / "bounded-growth-copy.bin", before_growth, before_growth.size);
    expect_code(bounded_growth, LocalRegistryTransactionErrorCode::LimitExceeded,
                "post-digest growth past budget is a limit error", failures);

    const fs::path replaced_source = root / "replaced-source.bin";
    expect(write_pattern_file(replaced_source, 4096U, 4U), "write replacement source", failures);
    const FileDigest before_replacement = require_digest(replaced_source);
    expect(write_pattern_file(replaced_source, 4096U, 5U),
           "replace source contents after first digest", failures);
    const auto replaced = registry_fs::copy_to_new_regular_file(
      replaced_source, root / "replaced-copy.bin", before_replacement, 8192U);
    expect_code(replaced, LocalRegistryTransactionErrorCode::ConcurrentModification,
                "same-size post-digest replacement is concurrent modification", failures);

    const auto destination_io = registry_fs::copy_to_new_regular_file(
      large_source, root / "missing-parent" / "copy.bin", large_expected, kLargeSize);
    expect_code(destination_io, LocalRegistryTransactionErrorCode::Io,
                "destination creation failure remains an I/O error", failures);

    const fs::path unsafe_source = root / "unsafe-source.bin";
    expect(write_pattern_file(unsafe_source, 64U, 6U), "write unsafe-type source", failures);
    const FileDigest before_unsafe_type = require_digest(unsafe_source);
    fs::remove(unsafe_source, error);
    expect(!error, "remove source before unsafe-type replacement", failures);
    fs::create_directory(unsafe_source, error);
    expect(!error, "replace source with directory", failures);
    const auto unsafe_type = registry_fs::copy_to_new_regular_file(
      unsafe_source, root / "unsafe-type-copy.bin", before_unsafe_type, 1024U);
    expect_code(unsafe_type, LocalRegistryTransactionErrorCode::UnsafePath,
                "post-digest non-file replacement is unsafe", failures);

#if !defined(_WIN32)
    const fs::path link_source = root / "link-source.bin";
    const fs::path link_target = root / "link-target.bin";
    expect(write_pattern_file(link_source, 64U, 7U) && write_pattern_file(link_target, 64U, 8U),
           "write symbolic-link fixtures", failures);
    const FileDigest before_link = require_digest(link_source);
    fs::remove(link_source, error);
    expect(!error, "remove source before symbolic-link replacement", failures);
    fs::create_symlink(link_target, link_source, error);
    expect(!error, "replace source with symbolic link", failures);
    const auto unsafe_link = registry_fs::copy_to_new_regular_file(
      link_source, root / "link-copy.bin", before_link, 1024U);
    expect_code(unsafe_link, LocalRegistryTransactionErrorCode::UnsafePath,
                "O_NOFOLLOW rejects a post-digest symbolic link", failures);

    const fs::path fifo_source = root / "fifo-source.bin";
    expect(write_pattern_file(fifo_source, 64U, 9U), "write FIFO fixture", failures);
    const FileDigest before_fifo = require_digest(fifo_source);
    fs::remove(fifo_source, error);
    expect(!error, "remove source before FIFO replacement", failures);
    const int fifo_result = ::mkfifo(fifo_source.c_str(), S_IRUSR | S_IWUSR);
    expect(fifo_result == 0, "replace source with FIFO", failures);
    if (fifo_result == 0) {
      const auto unsafe_fifo = registry_fs::copy_to_new_regular_file(
        fifo_source, root / "fifo-copy.bin", before_fifo, 1024U);
      expect_code(unsafe_fifo, LocalRegistryTransactionErrorCode::UnsafePath,
                  "O_NONBLOCK makes post-digest FIFO rejection nonblocking", failures);
    }
#endif
  } catch (const std::exception &exception) {
    std::cerr << "FAIL: fixture setup: " << exception.what() << '\n';
    ++failures;
  }

  fs::remove_all(root, error);
  expect(!error, "clean file-copy fixtures", failures);
  if (failures != 0) {
    std::cerr << failures << " local registry file-copy test(s) failed\n";
    return 1;
  }
  std::cout << "local registry file-copy tests passed\n";
  return 0;
}
