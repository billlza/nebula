#include "project_fingerprints_internal.hpp"
#include "project_package_sources_internal.hpp"

#include <array>
#include <cstdio>
#include <limits>
#include <memory>
#include <sstream>
#include <system_error>
#include <utility>

namespace nebula::cli::project_detail {
namespace {

class LockTextHash {
public:
  void update(std::string_view text) {
    for (unsigned char byte : text) {
      value_ ^= byte;
      value_ *= 1099511628211ULL;
    }
  }

  [[nodiscard]] std::string encode() const {
    std::ostringstream out;
    out << std::hex << value_;
    return out.str();
  }

private:
  std::uint64_t value_ = 1469598103934665603ULL;
};

enum class ReadMode { NativeText, SourceBytes };

template <typename Consume>
bool visit_text(const std::filesystem::path &path, ReadMode mode, Consume consume) {
  std::error_code error;
  if (!std::filesystem::is_regular_file(path, error))
    return false;

  // Schema v2 hashes retain native text translation. Parsing must see exactly
  // the bytes used by the stable on-disk SHA-256 check, including CRLF.
#if defined(_WIN32)
  auto *stream = ::_wfopen(path.c_str(), mode == ReadMode::SourceBytes ? L"rb" : L"r");
#else
  auto *stream = std::fopen(path.c_str(), mode == ReadMode::SourceBytes ? "rb" : "r");
#endif
  if (stream == nullptr)
    return false;
  const auto close = [](std::FILE *file) { std::fclose(file); };
  std::unique_ptr<std::FILE, decltype(close)> input(stream, close);
  std::array<char, 64U * 1024U> buffer;
  for (;;) {
    const auto count = std::fread(buffer.data(), 1, buffer.size(), input.get());
    if (std::ferror(input.get()) != 0)
      return false;
    if (count != 0 && !consume(std::string_view(buffer.data(), count)))
      return false;
    if (std::feof(input.get()) != 0)
      break;
    if (count == 0)
      return false;
  }
  return std::fclose(input.release()) == 0;
}

bool read_file(const std::filesystem::path &path, ReadMode mode, std::string &out) {
  std::string contents;
  if (!visit_text(path, mode, [&](std::string_view chunk) {
        contents.append(chunk);
        return true;
      })) {
    return false;
  }
  out = std::move(contents);
  return true;
}

} // namespace

bool read_text_file(const std::filesystem::path &path, std::string &out) {
  return read_file(path, ReadMode::NativeText, out);
}

bool read_source_bytes(const std::filesystem::path &path, std::string &out) {
  return read_file(path, ReadMode::SourceBytes, out);
}

std::string stable_hash_string(std::string_view text) {
  LockTextHash hash;
  hash.update(text);
  return hash.encode();
}

std::optional<std::string> hash_project_text(const std::filesystem::path &path,
                                              std::uintmax_t limit, std::string &detail) {
  detail.clear();
  LockTextHash hash;
  if (!visit_text(path, ReadMode::NativeText, [&](std::string_view chunk) {
        if (chunk.size() > limit) {
          detail = "file exceeded the bounded per-file limit while being read: " + path.string();
          return false;
        }
        limit -= chunk.size();
        hash.update(chunk);
        return true;
      })) {
    if (detail.empty())
      detail = "could not read project file: " + path.string();
    return std::nullopt;
  }
  return hash.encode();
}

std::optional<std::string>
fingerprint_mismatch(const ::LockedPackage &pkg, std::string_view source, std::string_view integrity) {
  // The integrity fingerprint incorporates the source fingerprint. Report the
  // source first when both changed so callers can identify the original input.
  if (pkg.source_fingerprint != source)
    return "source fingerprint changed for package " + pkg.name;
  if (pkg.integrity_fingerprint != integrity)
    return "integrity fingerprint changed for package " + pkg.name;
  return std::nullopt;
}

std::optional<LocalFingerprints>
local_package_fingerprints(const ::LockedPackage &pkg, const ::PackageManifest &manifest,
                           std::string &detail) {
  detail.clear();
  if (pkg.source_kind == "registry") {
    detail = "registry packages require a bounded tree snapshot";
    return std::nullopt;
  }
  if (pkg.source_kind == "workspace") {
    return LocalFingerprints{stable_hash_string("workspace-source\n" + pkg.manifest_hash),
                             stable_hash_string("workspace\n" + pkg.manifest_hash)};
  }

  std::ostringstream identity;
  for (const auto &file : collect_package_source_files(pkg, manifest)) {
    std::error_code error;
    const auto relative = std::filesystem::relative(file, pkg.root, error);
    if (error || relative.empty()) {
      detail = "cannot compute package-relative path for " + file.string();
      return std::nullopt;
    }
    const auto hash = hash_project_text(file, std::numeric_limits<std::uintmax_t>::max(), detail);
    if (!hash)
      return std::nullopt;
    identity << "path=" << relative.generic_string() << "\n";
    identity << "hash=" << *hash << "\n";
  }

  // Derive both fields from the same observed bytes, including for check.
  // Never use the source fingerprint supplied by the lockfile as input.
  auto source = stable_hash_string(identity.str());
  std::ostringstream integrity;
  integrity << "name=" << pkg.name << "\n";
  integrity << "version=" << pkg.version << "\n";
  integrity << "source_kind=" << pkg.source_kind << "\n";
  if (pkg.source_kind != "path" && pkg.source_kind != "implicit")
    integrity << "source_hint=" << pkg.source_hint << "\n";
  integrity << "resolved_rev=" << pkg.resolved_rev << "\n";
  integrity << "manifest_hash=" << pkg.manifest_hash << "\n";
  integrity << "source_fingerprint=" << source << "\n";
  return LocalFingerprints{std::move(source), stable_hash_string(integrity.str())};
}

} // namespace nebula::cli::project_detail
