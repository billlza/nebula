#pragma once

#include <cstddef>
#include <filesystem>
#include <string>
#include <string_view>

struct CompilePipelineResult;

namespace nebula::cli::pipeline_cache {

inline constexpr int kSchemaVersion = 5;
// A cache miss must not require loading an unbounded file. Larger results
// still compile and run, with the usual cache-write diagnostic.
inline constexpr std::size_t kMaxEntryBytes = 128U * 1024U * 1024U;

[[nodiscard]] bool write(const std::filesystem::path &path, std::string_view stage_key,
                         const CompilePipelineResult &result, std::string &detail);

// On failure the destination is unchanged. Checksums detect corruption, not
// authorship. The cache directory must still be controlled by its owner.
[[nodiscard]] bool read(const std::filesystem::path &path, std::string_view stage_key,
                        CompilePipelineResult &result, std::string &detail, std::size_t &retries);

} // namespace nebula::cli::pipeline_cache
