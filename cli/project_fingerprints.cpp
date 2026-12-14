#include "cli/project_fingerprints_internal.hpp"
#include "cli/artifact_digest.hpp"
#include "cli/project_path_identity_internal.hpp"
#include "cli/project_package_sources_internal.hpp"

#include <algorithm>
#include <array>
#include <cstdio>
#include <limits>
#include <memory>
#include <sstream>
#include <system_error>
#include <unordered_map>
#include <utility>
#include <vector>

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

// Source traversal order is part of the cache key. Only use the index for
// lookup, never for emission. Indices survive growth of the identity vector.
std::optional<BuildInputConflict> bind_loaded_sources(::LoadedProjectInput &input,
                                                      std::ostream &cache_seed) {
  auto &identities = input.build_input_identities;
  std::unordered_map<fs::path, std::size_t> first_identity;
  first_identity.reserve(identities.size() + input.sources.size());
  for (std::size_t i = 0; i < identities.size(); ++i)
    first_identity.try_emplace(identities[i].path, i);

  for (const auto &source : input.sources) {
    const auto path = absolute_normalized(fs::path(source.path));
    const auto *bytes = reinterpret_cast<const std::uint8_t *>(source.text.data());
    const FileDigest loaded{source.text.size(), sha256_hex({bytes, source.text.size()})};
    const auto disk = sha256_file(path);
    if (!disk.ok() || *disk.value != loaded) {
      return BuildInputConflict{BuildInputConflict::Kind::ChangedSource, path,
                                disk.ok() ? "on-disk bytes differ from the parsed source snapshot"
                                          : disk.detail};
    }

    const auto [entry, inserted] = first_identity.try_emplace(path, identities.size());
    if (!inserted) {
      const auto &first = identities[entry->second];
      if (first.size != loaded.size || first.sha256 != loaded.sha256) {
        return BuildInputConflict{BuildInputConflict::Kind::ConflictingSource, path,
                                  "the same canonical source path was observed with different "
                                  "bytes during loading"};
      }
      continue;
    }
    identities.push_back({path, loaded.size, loaded.sha256});
    cache_seed << "input.role=loaded_source\n";
    cache_seed << "input.path=" << path.generic_string() << "\n";
    cache_seed << "input.size=" << loaded.size << "\n";
    cache_seed << "input.sha256=" << loaded.sha256 << "\n";
  }
  return std::nullopt;
}

} // namespace

bool read_text_file(const std::filesystem::path &path, std::string &out) {
  return read_file(path, ReadMode::NativeText, out);
}

bool read_source_bytes(const std::filesystem::path &path, std::string &out) {
  return read_file(path, ReadMode::SourceBytes, out);
}

std::vector<fs::path> collect_package_build_inputs(const ::LockedPackage &package,
                                                   const ::PackageManifest &manifest,
                                                   std::string &detail) {
  auto files = collect_package_source_files(package, manifest, &detail);
  if (!detail.empty() || package.manifest_path.empty())
    return files;

  // The source collector already returns unique, generic-string ordered
  // paths. A native include directory may already contain the manifest.
  const auto key = package.manifest_path.generic_string();
  const auto pos = std::lower_bound(
    files.begin(), files.end(), key,
    [](const fs::path &path, const std::string &value) { return path.generic_string() < value; });
  if (pos == files.end() || *pos != package.manifest_path)
    files.insert(pos, package.manifest_path);
  return files;
}

std::optional<BuildInputConflict> finalize_build_inputs(::LoadedProjectInput &input,
                                                        std::ostream &cache_seed) {
  if (auto conflict = bind_loaded_sources(input, cache_seed))
    return conflict;

  // Earlier package and native inputs may contain several snapshots of one
  // file. Check every observation before collapsing identical entries.
  auto &identities = input.build_input_identities;
  if (identities.size() < 2)
    return std::nullopt;

  // Preserve the cache's portable byte order without converting both paths
  // on every comparison. The original index breaks ties in discovery order.
  std::vector<std::pair<std::string, std::size_t>> order;
  order.reserve(identities.size());
  for (std::size_t i = 0; i < identities.size(); ++i)
    order.emplace_back(identities[i].path.generic_string(), i);
  std::sort(order.begin(), order.end());

  std::vector<BuildInputFileIdentity> sorted;
  sorted.reserve(identities.size());
  for (const auto &item : order) {
    auto &current = identities[item.second];
    if (sorted.empty() || sorted.back().path != current.path) {
      sorted.push_back(std::move(current));
      continue;
    }
    const auto &previous = sorted.back();
    if (previous.size != current.size || previous.sha256 != current.sha256) {
      return BuildInputConflict{
        BuildInputConflict::Kind::ConflictingInput, current.path,
        "the same canonical input path produced different SHA-256 snapshots"};
    }
  }
  identities = std::move(sorted);
  return std::nullopt;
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
