#include "cli/atomic_file.hpp"
#include "cli/staged_file.hpp"
#include "private_fixture_directory.hpp"

#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>

#if !defined(_WIN32)
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace {

namespace fs = std::filesystem;
using nebula::cli::write_new_regular_file;

void require(bool ok, std::string_view message) {
  if (!ok)
    throw std::runtime_error(std::string(message));
}

void check_exclusive_writes(const fs::path &root) {
  const fs::path output = root / "stage.bin";
  const fs::path second = root / "second.bin";
  std::string detail;
  nebula::cli::ExclusiveStagedFileWriter writer;
  require(!writer.write({}, detail) && !detail.empty(), "closed writer accepted an empty write");
  require(writer.create(output, detail), "create staging file");
  require(!writer.create(second, detail) && !detail.empty(), "forgot the first open file");
  require(!fs::exists(second), "second create left an unexpected output");
  constexpr std::string_view data("a\0b", 3);
  require(writer.write(std::span<const char>(data), detail), "write binary data");
  require(writer.close(detail) && writer.close(detail), "close writer twice");
  require(!write_new_regular_file(output, "replacement", detail) && !detail.empty(),
          "existing staged output was overwritten");
  require(write_new_regular_file(second, "", detail) && detail.empty() &&
            fs::file_size(second) == 0,
          "empty file must be created");
  std::ifstream input(output, std::ios::binary);
  const std::string readback{std::istreambuf_iterator<char>(input),
                             std::istreambuf_iterator<char>()};
  require(!input.bad() && readback == data, "staged bytes changed");
}

void check_create_only(const fs::path &root) {
  using nebula::cli::create_file_atomically;
  const auto directory = root / "create";
  require(fs::create_directory(directory), "create output directory");
  const auto path = directory / "object.o";
  std::string detail;
  constexpr std::string_view bytes("a\0b", 3);
  require(create_file_atomically(path, bytes, detail) && detail.empty(), "create new output");
  require(!create_file_atomically(path, "replacement", detail) && !detail.empty(),
          "create-only publication replaced another writer's output");
  {
    std::ifstream file(path, std::ios::binary);
    const std::string contents{std::istreambuf_iterator<char>(file),
                               std::istreambuf_iterator<char>()};
    require(!file.bad() && contents == bytes, "create-only publication changed original bytes");
  }
  require(fs::remove(path) && fs::is_empty(directory), "create-only publication leaked staging files");
}

void check_matching_update(const fs::path &root) {
  using nebula::cli::replace_matching_file_atomically;
  const fs::path directory = root / "update";
  require(fs::create_directory(directory), "create update directory");
  const auto path = directory / "source.nb";
  std::string detail;
  require(!replace_matching_file_atomically(path, "", "new", detail) && !detail.empty(),
          "replacement recreated a missing source");
  require(fs::is_empty(directory), "missing source left a staging file");
  constexpr std::string_view original("a\0c", 3);
  require(write_new_regular_file(path, original, detail), "create source");
  const auto read = [&] {
    std::ifstream input(path, std::ios::binary);
    require(input.is_open(), "source disappeared");
    std::string bytes{std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
    require(!input.bad(), "failed to read updated source");
    return bytes;
  };
  for (const auto expected : {std::string_view("a\0b", 3), original.substr(0, 1),
                              std::string_view("a\0cd", 4)}) {
    require(!replace_matching_file_atomically(path, expected, "next", detail) && !detail.empty(),
            "a stale snapshot overwrote the current source");
    require(read() == original, "mismatched update changed original bytes");
  }
  require(replace_matching_file_atomically(path, original, "", detail) && detail.empty(),
          "could not replace a matching file with empty contents");
  require(read().empty(), "empty update was not published");
  require(replace_matching_file_atomically(path, "", "next", detail) && detail.empty(),
          "could not replace a matching empty file");
  require(read() == "next", "replacement content changed");
  require(fs::remove(path) && fs::is_empty(directory), "update left staging files");
}

#if !defined(_WIN32)
struct stat inspect(const fs::path &path) {
  struct stat state{};
  require(::lstat(path.c_str(), &state) == 0, "inspect fixture");
  return state;
}

void check_sealing(const fs::path &root) {
  const auto directory = inspect(root);
  const auto device = static_cast<std::uint64_t>(directory.st_dev);
  const auto inode = static_cast<std::uint64_t>(directory.st_ino);
  const auto artifact = root / "product";
  const auto alias = root / "alias";
  std::string detail;
  require(write_new_regular_file(artifact, "linker output", detail), "write linker fixture");
  require((inspect(artifact).st_mode & 0777) == 0600, "private staging file was not owner-only");
  require(::chmod(artifact.c_str(), 0775) == 0, "set fixture linker mode");
  const auto reject = [&](const fs::path &path) {
    const int fd = nebula::cli::open_staged_for_sealing(path, device, inode, detail);
    if (fd >= 0)
      require(::close(fd) == 0, "close unexpected descriptor");
    require(fd < 0 && !detail.empty(), "unbound fixture was accepted for sealing");
  };
  fs::create_hard_link(artifact, alias);
  reject(artifact);
  require((inspect(alias).st_mode & 0777) == 0775, "changed a linked fixture");
  fs::remove(alias);
  fs::create_symlink(artifact, alias);
  reject(alias);
  require((inspect(artifact).st_mode & 0777) == 0775, "changed a symlink target");
  nebula::test::PrivateFixtureDirectory other("different-stage");
  const auto unrelated = other.path() / "product";
  require(write_new_regular_file(unrelated, "other", detail), "create unrelated fixture");
  require(::chmod(unrelated.c_str(), 0660) == 0, "set unrelated fixture mode");
  reject(unrelated);
  require((inspect(unrelated).st_mode & 0777) == 0660, "changed file in a different directory");
  const int fd = nebula::cli::open_staged_for_sealing(artifact, device, inode, detail);
  require(fd >= 0, "open single-link output for sealing");
  require(::close(fd) == 0, "close sealed output");
  require(detail.empty() && (inspect(artifact).st_mode & 0777) == 0755,
          "linker mode must lose only non-owner writes");
  require(::chmod(artifact.c_str(), 0500) == 0, "set restricted linker mode");
  const int restricted = nebula::cli::open_staged_for_sealing(artifact, device, inode, detail);
  require(restricted >= 0 && ::close(restricted) == 0, "seal restricted output");
  require((inspect(artifact).st_mode & 0777) == 0500, "sealing granted additional access");
}
#endif
} // namespace

int main() {
  try {
    nebula::test::PrivateFixtureDirectory root("staged-file");
    check_exclusive_writes(root.path());
    check_create_only(root.path());
    check_matching_update(root.path());
#if !defined(_WIN32)
    check_sealing(root.path());
#endif
  } catch (const std::exception &error) {
    std::cerr << "staged_file_test: " << error.what() << '\n';
    return 1;
  }
  std::cout << "staged-file-tests-ok\n";
  return 0;
}
