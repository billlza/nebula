#include "runtime/nebula_runtime.hpp"

#include <chrono>
#include <filesystem>
#include <iostream>
#include <string>

#if !defined(_WIN32)
#include <csignal>
#include <sys/resource.h>
#endif

namespace {

namespace fs = std::filesystem;
using namespace nebula::rt;

bool has_content(const std::string& path, const std::string& expected) {
  const auto bytes = fs_read_bytes(path);
  return bytes.ok && result_ok_ref(bytes).data == expected;
}

bool roundtrip(const fs::path& directory) {
  const auto path = (directory / "contents").string();
  for (const auto size : {0U, 1U, 65535U, 65536U, 65537U, 131072U, 1048579U}) {
    std::string value(size, '\0');
    for (std::size_t i = 0; i < value.size(); ++i) value[i] = static_cast<char>(i % 256U);
    if (!fs_write_bytes(path, Bytes{value}).ok || !has_content(path, value)) return false;
    value += std::string("\0\r\n\xff", 4);
    if (!fs_write_bytes_atomic(path, Bytes{value}).ok || !has_content(path, value)) return false;
    if (fs_read_string(path).ok) return false;
  }
  const std::string text = std::string(65535, 'x') + "\xe2\x82\xac" + std::string("a\0b", 3);
  if (!fs_write_string_atomic(path, text).ok) return false;
  const auto read = fs_read_string(path);
  return read.ok && result_ok_ref(read) == text;
}

bool rejects_truncated_paths(const fs::path& directory) {
  const auto file = (directory / "unmodified").string();
  if (!fs_write_string(file, "original").ok) return false;
  const auto suffix = std::string("\0ignored", 8);
  const auto invalid = file + suffix;
  const auto invalid_dir = directory.string() + suffix;
  return !fs_exists(invalid).ok && !fs_is_file(invalid).ok && !fs_is_dir(invalid_dir).ok &&
         !fs_read_string(invalid).ok && !fs_read_bytes(invalid).ok &&
         !fs_create_dir_all(invalid_dir).ok && !fs_list_dir(invalid_dir).ok &&
         !fs_write_bytes(invalid, Bytes{"changed"}).ok && !fs_write_string(invalid, "bad").ok &&
         !fs_write_bytes_atomic(invalid, Bytes{"changed"}).ok &&
         !fs_write_string_atomic(invalid, "bad").ok && !fs_remove_file(invalid).ok &&
         has_content(file, "original");
}

bool exclusive_creation(const fs::path& directory) {
  const auto target = directory / "existing";
  const std::string text("must stay intact\0", 17);
  if (!fs_write_string(target.string(), text).ok) return false;
  file_io::File output;
  const auto conflict = output.open(target, file_io::Mode::CreateNew);
  if (conflict != std::errc::file_exists || !has_content(target.string(), text)) return false;
  if (!output.write_all({}) || !output.close()) return false;
  const auto other = directory / "new";
  if (output.open(other, file_io::Mode::CreateNew)) return false;
  if (output.write_all(text) || output.close()) return false;
  return has_content(other.string(), text);
}

bool utf8_boundaries(const fs::path&) {
  for (unsigned offset = 0; offset < 33; ++offset) {
    const std::string prefix(offset, 'a');
    const std::string suffix(33 - offset, '\0');
    for (const auto* valid : {"\x7f", "\xc2\x80", "\xe0\xa0\x80", "\xf4\x8f\xbf\xbf"}) {
      if (!is_valid_utf8(prefix + valid + suffix)) return false;
    }
    for (const auto* invalid : {"\x80", "\xc0\x80", "\xc2", "\xe0\x9f\xbf", "\xed\xa0\x80",
                                "\xef\xbf", "\xf0\x80\x80\x80", "\xf4\x90\x80\x80", "\xff"}) {
      if (is_valid_utf8(prefix + invalid) || is_valid_utf8(prefix + invalid + suffix)) return false;
    }
  }
  return true;
}

bool failed_publication(const fs::path& directory) {
  const auto target = directory / "directory";
  if (!fs::create_directory(target)) return false;
  const auto result = fs_write_string_atomic(target.string(), "cannot replace a directory");
  return !result.ok && !result_err_ref(result).empty() && fs::is_directory(target) &&
         std::distance(fs::directory_iterator(directory), fs::directory_iterator{}) == 1;
}

#if !defined(_WIN32)
bool write_limit(const fs::path& directory) {
  const auto plain = (directory / "plain").string();
  const auto atomic = (directory / "atomic").string();
  if (!fs_write_string_atomic(atomic, "original").ok) return false;

  // This limit applies only to the test process. A small buffered write may
  // appear to succeed until the stream is flushed or closed.
  struct rlimit original {};
  if (::getrlimit(RLIMIT_FSIZE, &original) != 0) return false;
  auto limit = original;
  limit.rlim_cur = 4;
  const auto previous = std::signal(SIGXFSZ, SIG_IGN);
  if (previous == SIG_ERR) return false;
  if (::setrlimit(RLIMIT_FSIZE, &limit) != 0) {
    std::signal(SIGXFSZ, previous);
    return false;
  }
  const auto small = fs_write_string(plain, "123456789");
  const auto replacement = fs_write_string_atomic(atomic, "123456789");
  const auto large = fs_write_bytes_atomic(atomic, Bytes{std::string(131072, 'x')});
  const bool restored = ::setrlimit(RLIMIT_FSIZE, &original) == 0;
  if (std::signal(SIGXFSZ, previous) == SIG_ERR || !restored) return false;
  const auto count = std::distance(fs::directory_iterator(directory), fs::directory_iterator{});
  const bool ok = !small.ok && !replacement.ok && !large.ok && has_content(atomic, "original") &&
                  count == 2 && !result_err_ref(small).empty() &&
                  !result_err_ref(replacement).empty() && !result_err_ref(large).empty();
  if (!ok) {
    std::cerr << "write limit results " << small.ok << ' ' << replacement.ok << ' ' << large.ok
              << ", remaining entries " << count << '\n';
  }
  return ok;
}
#endif

} // namespace

int main() {
  const auto nonce = std::chrono::steady_clock::now().time_since_epoch().count();
  const auto root = fs::temp_directory_path() / ("nebula-runtime-files-" + std::to_string(nonce));
  if (!fs::create_directory(root)) return 1;
  bool ok = true;
  const auto run = [&](const std::string& name, bool (*check)(const fs::path&)) {
    const auto directory = root / name;
    if (!fs::create_directory(directory) || !check(directory)) {
      std::cerr << "runtime file check failed: " << name << '\n';
      ok = false;
    }
  };
  run("roundtrip", roundtrip);
  run("paths", rejects_truncated_paths);
  run("exclusive", exclusive_creation);
  run("utf8", utf8_boundaries);
  run("publication", failed_publication);
#if !defined(_WIN32)
  run("write-limit", write_limit);
#endif
  fs::remove_all(root);
  return ok ? 0 : 1;
}
