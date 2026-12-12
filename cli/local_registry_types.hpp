#pragma once

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <string>

namespace nebula::cli {

struct LocalRegistryTreeLimits {
  std::size_t max_entries = 10'000U;
  std::uintmax_t max_file_bytes = 64ULL * 1024ULL * 1024ULL;
  std::uintmax_t max_total_file_bytes = 256ULL * 1024ULL * 1024ULL;
  std::size_t max_relative_path_bytes = 1024U;
};

enum class LocalRegistryTransactionErrorCode : std::uint8_t {
  None,
  InvalidPlan,
  UnsafePath,
  LimitExceeded,
  Busy,
  AlreadyExists,
  Io,
  ConcurrentModification,
  Publication,
  RollbackIncomplete,
  CleanupIncomplete,
};

struct LocalRegistryTransactionError {
  LocalRegistryTransactionErrorCode code = LocalRegistryTransactionErrorCode::None;
  std::string operation;
  std::filesystem::path path;
  std::string detail;
};

} // namespace nebula::cli
