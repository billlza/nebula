#pragma once

#include <filesystem>
#include <span>
#include <string>

namespace nebula::cli::local_registry_internal {

// Owns one exclusively-created, no-follow staging output. The concrete native
// handle remains private to the output module; source-copy code only streams
// validated bytes through this narrow writer boundary.
class ExclusiveStagedFileWriter final {
public:
  ExclusiveStagedFileWriter() = default;
  ExclusiveStagedFileWriter(const ExclusiveStagedFileWriter &) = delete;
  ExclusiveStagedFileWriter &operator=(const ExclusiveStagedFileWriter &) = delete;
  ~ExclusiveStagedFileWriter();

  [[nodiscard]] bool create(const std::filesystem::path &path, std::string &detail);
  [[nodiscard]] bool write(std::span<const char> bytes, std::string &detail);
  [[nodiscard]] bool close(std::string &detail) noexcept;

private:
#if defined(_WIN32)
  void *handle_ = nullptr;
#else
  int descriptor_ = -1;
#endif
};

} // namespace nebula::cli::local_registry_internal
