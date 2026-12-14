#include "cli/pipeline_disk_cache.hpp"

#include "cli/artifact_digest.hpp"
#include "cli/atomic_file.hpp"
#include "cli/cli_shared.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <type_traits>
#include <utility>
#include <vector>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace nebula::cli::pipeline_cache {
namespace {
using frontend::Diagnostic;
using frontend::DiagnosticRisk;
using frontend::DiagnosticStage;
using frontend::Severity;
using frontend::SourcePos;
using frontend::Span;

constexpr std::string_view kMagic = "NBLDC10";
constexpr std::size_t kDigestBytes = 64;
constexpr std::size_t kMaxPayload = kMaxEntryBytes - kDigestBytes;
constexpr std::array text_fields{
  &Diagnostic::code,
  &Diagnostic::message,
  &Diagnostic::category,
  &Diagnostic::cause,
  &Diagnostic::impact,
  &Diagnostic::machine_reason,
  &Diagnostic::machine_subreason,
  &Diagnostic::machine_detail,
  &Diagnostic::machine_trigger_family,
  &Diagnostic::machine_trigger_family_detail,
  &Diagnostic::machine_trigger_subreason,
  &Diagnostic::machine_owner,
  &Diagnostic::machine_owner_reason,
  &Diagnostic::machine_owner_reason_detail,
  &Diagnostic::caused_by_code,
};

std::string checksum(std::string_view payload) {
  return sha256_hex({reinterpret_cast<const std::uint8_t *>(payload.data()), payload.size()});
}

#if defined(_WIN32)
// Concurrent MoveFileExW replacements of the same cache entry can return
// access denied. Coordinate only the publication, across compiler processes
// as well as threads. Readers continue to observe atomic file replacements.
bool publish_record(const std::filesystem::path &path, std::string_view stage_key,
                    const std::string &data, std::string &detail) {
  const auto digest = checksum(stage_key);
  const std::wstring name =
    L"Local\\Nebula.PipelineCache." + std::wstring(digest.begin(), digest.end());
  bool acquired = false;
  DWORD cleanup = ERROR_SUCCESS;
  const auto release = [&](HANDLE handle) noexcept {
    if (acquired && !::ReleaseMutex(handle))
      cleanup = ::GetLastError();
    if (!::CloseHandle(handle) && cleanup == ERROR_SUCCESS)
      cleanup = ::GetLastError();
  };
  std::unique_ptr<void, decltype(release)> lock(::CreateMutexW(nullptr, FALSE, name.c_str()),
                                                release);
  if (!lock) {
    detail =
      "cannot open cache publication mutex, Windows error " + std::to_string(::GetLastError());
    return false;
  }
  constexpr DWORD timeout_ms = 5000;
  const DWORD waited = ::WaitForSingleObject(lock.get(), timeout_ms);
  acquired = waited == WAIT_OBJECT_0 || waited == WAIT_ABANDONED;
  bool published = false;
  if (waited == WAIT_OBJECT_0) {
    published = replace_file_atomically(path, data, detail);
  } else if (waited == WAIT_TIMEOUT) {
    detail = "cache publication wait exceeded five seconds";
  } else if (waited == WAIT_ABANDONED) {
    detail = "previous cache publisher exited while holding the mutex";
  } else {
    detail = "cache publication wait failed, Windows error " + std::to_string(::GetLastError());
  }
  lock.reset();
  if (cleanup != ERROR_SUCCESS) {
    if (!detail.empty())
      detail += ". ";
    detail += "cache publication mutex cleanup failed, Windows error " + std::to_string(cleanup);
    return false;
  }
  return published;
}
#endif

// The stage key includes the exact compiler digest. Fixed-width scalars use
// that compiler's native representation and strings carry their byte count.
struct Writer {
  std::string data;
  std::size_t vector_budget = kMaxEntryBytes;

  bool append(std::string_view value) {
    if (value.size() > kMaxPayload - data.size())
      return false;
    data.append(value);
    return true;
  }

  template <class T> bool number(T value) {
    static_assert(std::is_arithmetic_v<T> && !std::is_same_v<T, bool>);
    return append({reinterpret_cast<const char *>(&value), sizeof(value)});
  }

  bool flag(bool value) { return number<std::uint8_t>(value ? 1U : 0U); }

  bool text(std::string_view value) {
    return value.size() <= kMaxPayload && number(static_cast<std::uint32_t>(value.size())) &&
           append(value);
  }

  template <class T, class Encode> bool list(const std::vector<T> &values, Encode encode) {
    if (values.size() > vector_budget / sizeof(T))
      return false;
    vector_budget -= values.size() * sizeof(T);
    return number(static_cast<std::uint32_t>(values.size())) &&
           std::all_of(values.begin(), values.end(), encode);
  }

  bool position(const SourcePos &pos) {
    return number<std::uint64_t>(pos.offset) && number<std::int32_t>(pos.line) &&
           number<std::int32_t>(pos.col);
  }

  bool span(const Span &value) {
    return position(value.start) && position(value.end) && text(value.source_path.str());
  }

  bool diagnostic(const Diagnostic &d) {
    if (!number(static_cast<std::uint8_t>(d.severity)) ||
        !number(static_cast<std::uint8_t>(d.stage)) || !number(static_cast<std::uint8_t>(d.risk)) ||
        !flag(d.predictive) || !flag(d.confidence.has_value()) ||
        (d.confidence && (!std::isfinite(*d.confidence) || !number(*d.confidence))) ||
        !span(d.span))
      return false;
    for (const auto field : text_fields)
      if (!text(d.*field))
        return false;
    return list(d.suggestions, [&](const auto &s) { return text(s); }) &&
           list(d.related_spans, [&](const auto &s) { return span(s); });
  }
};

struct Reader {
  std::string_view remaining;
  std::size_t vector_budget = kMaxEntryBytes;

  template <class T> bool number(T &value) {
    static_assert(std::is_arithmetic_v<T> && !std::is_same_v<T, bool>);
    if (remaining.size() < sizeof(T))
      return false;
    std::memcpy(&value, remaining.data(), sizeof(T));
    remaining.remove_prefix(sizeof(T));
    return true;
  }

  bool size(std::size_t &value) {
    std::uint64_t n = 0;
    if (!number(n) || !std::in_range<std::size_t>(n))
      return false;
    value = static_cast<std::size_t>(n);
    return true;
  }

  bool flag(bool &value) {
    std::uint8_t n = 0;
    if (!number(n) || n > 1U)
      return false;
    value = n != 0;
    return true;
  }

  bool text(std::string &value) {
    std::uint32_t n = 0;
    if (!number(n) || n > remaining.size())
      return false;
    value.assign(remaining.substr(0, n));
    remaining.remove_prefix(n);
    return true;
  }

  template <class T, class Decode> bool list(std::vector<T> &values, Decode decode) {
    std::uint32_t count = 0;
    if (!number(count) || count > remaining.size() || count > vector_budget / sizeof(T))
      return false;
    vector_budget -= count * sizeof(T);
    // Never reserve solely from a count in the file. Decode one complete
    // element at a time before committing it to the result.
    for (std::uint32_t i = 0; i < count; ++i) {
      T value;
      if (!decode(value))
        return false;
      values.push_back(std::move(value));
    }
    return true;
  }

  bool position(SourcePos &pos) {
    std::int32_t line = 0;
    std::int32_t col = 0;
    if (!size(pos.offset) || !number(line) || !number(col))
      return false;
    pos.line = line;
    pos.col = col;
    return true;
  }

  bool span(Span &value) {
    std::string path;
    if (!position(value.start) || !position(value.end) || !text(path))
      return false;
    value.set_source_path(std::move(path));
    return true;
  }

  bool diagnostic(Diagnostic &d) {
    std::uint8_t severity = 0;
    std::uint8_t stage = 0;
    std::uint8_t risk = 0;
    bool confidence = false;
    if (!number(severity) || severity > static_cast<std::uint8_t>(Severity::Note) ||
        !number(stage) || stage > static_cast<std::uint8_t>(DiagnosticStage::Build) ||
        !number(risk) || risk > static_cast<std::uint8_t>(DiagnosticRisk::Critical) ||
        !flag(d.predictive) || !flag(confidence))
      return false;
    d.severity = static_cast<Severity>(severity);
    d.stage = static_cast<DiagnosticStage>(stage);
    d.risk = static_cast<DiagnosticRisk>(risk);
    if (confidence) {
      double value = 0.0;
      if (!number(value) || !std::isfinite(value))
        return false;
      d.confidence = value;
    }
    if (!span(d.span))
      return false;
    for (const auto field : text_fields)
      if (!text(d.*field))
        return false;
    return list(d.suggestions, [&](auto &s) { return text(s); }) &&
           list(d.related_spans, [&](auto &s) { return span(s); });
  }
};

bool consistent(const CompilePipelineResult &result) {
  const auto &diags = result.diags;
  return result.has_cached_cpp == !result.cached_cpp.empty() &&
         result.has_error ==
           std::any_of(diags.begin(), diags.end(), [](const auto &d) { return d.is_error(); }) &&
         result.has_warning ==
           std::any_of(diags.begin(), diags.end(), [](const auto &d) { return d.is_warning(); }) &&
         result.has_note ==
           std::any_of(diags.begin(), diags.end(), [](const auto &d) { return d.is_note(); });
}
} // namespace

bool write(const std::filesystem::path &path, std::string_view stage_key,
           const CompilePipelineResult &result, std::string &detail) {
  if (stage_key.empty() || !consistent(result)) {
    detail = "inconsistent analysis cache result";
    return false;
  }
  Writer out;
  if (!out.append(kMagic) || !out.text(stage_key) ||
      !out.number<std::uint64_t>(result.analysis_elapsed_ms) ||
      !out.number<std::uint64_t>(result.fn_count) || !out.number<std::uint64_t>(result.cfg_nodes) ||
      !out.number<std::uint64_t>(result.dead_bindings_removed) || !out.flag(result.has_error) ||
      !out.flag(result.has_warning) || !out.flag(result.has_note) ||
      !out.flag(result.has_cached_cpp) || !out.text(result.cached_cpp) ||
      !out.list(result.diags, [&](const auto &diag) { return out.diagnostic(diag); })) {
    detail = "analysis cache result exceeds the record bounds or has invalid diagnostics";
    return false;
  }
  out.data += checksum(out.data);
#if defined(_WIN32)
  return publish_record(path, stage_key, out.data, detail);
#else
  return replace_file_atomically(path, out.data, detail);
#endif
}

bool read(const std::filesystem::path &path, std::string_view stage_key,
          CompilePipelineResult &result, std::string &detail, std::size_t &retries) {
  // Another compiler can publish or touch this entry during the read.
  // Reopen only for an unstable snapshot. Each attempt repeats all checks.
  retries = 0;
  auto file = read_stable_file_prefix(path, kMaxEntryBytes, kMaxEntryBytes);
  while (file.error == FileDigestErrorCode::Unstable && retries < 2) {
    ++retries;
    file = read_stable_file_prefix(path, kMaxEntryBytes, kMaxEntryBytes);
  }
  if (!file.ok()) {
    detail = file.detail;
    return false;
  }
  const auto &bytes = file.value->bytes;
  if (bytes.size() < kMagic.size() + kDigestBytes || file.value->file_size != bytes.size()) {
    detail = "incomplete analysis cache record";
    return false;
  }
  const std::string_view entry(reinterpret_cast<const char *>(bytes.data()), bytes.size());
  const auto payload = entry.substr(0, entry.size() - kDigestBytes);
  if (!payload.starts_with(kMagic) || checksum(payload) != entry.substr(payload.size())) {
    detail = "analysis cache format or checksum mismatch";
    return false;
  }
  Reader in{payload.substr(kMagic.size())};
  CompilePipelineResult decoded;
  std::string key;
  if (stage_key.empty() || !in.text(key) || key != stage_key ||
      !in.size(decoded.analysis_elapsed_ms) || !in.size(decoded.fn_count) ||
      !in.size(decoded.cfg_nodes) || !in.size(decoded.dead_bindings_removed) ||
      !in.flag(decoded.has_error) || !in.flag(decoded.has_warning) || !in.flag(decoded.has_note) ||
      !in.flag(decoded.has_cached_cpp) || !in.text(decoded.cached_cpp) ||
      !in.list(decoded.diags, [&](auto &diag) { return in.diagnostic(diag); }) ||
      !in.remaining.empty() || !consistent(decoded)) {
    detail = "invalid analysis cache key or contents";
    return false;
  }
  detail.clear();
  result = std::move(decoded);
  return true;
}

} // namespace nebula::cli::pipeline_cache
