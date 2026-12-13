#pragma once

#include <cstdint>
#include <filesystem>
#include <span>
#include <string>
#include <string_view>
#include <system_error>

namespace nebula::cli {

// As with generated source files, the process mask may restrict access
// further. Never change permissions on an existing path. Callers still need
// to validate the resulting directory chain before publishing artifacts.
[[nodiscard]] std::error_code create_output_directories(const std::filesystem::path &path);

// Scaffolded files need both missing parents and an exclusive final create.
[[nodiscard]] bool write_new_project_file(const std::filesystem::path &path,
                                          std::string_view contents, std::string &detail);

// Windows inherits the staging directory ACL. On POSIX, generated source
// files keep the usual read permissions (subject to umask), never shared write.
// Registry contents and private compiler probes remain owner-only.
enum class StagedFileKind { Private, GeneratedSource };

[[nodiscard]] bool write_new_regular_file(const std::filesystem::path &path,
                                          std::string_view contents, std::string &detail,
                                          StagedFileKind kind = StagedFileKind::Private);

#if !defined(_WIN32)
// Only the initial seal of new staged outputs may remove shared write access.
// Returns a read descriptor owned by the caller, or -1 with a diagnostic.
[[nodiscard]] int open_staged_for_sealing(const std::filesystem::path &path,
                                          std::uint64_t directory_device,
                                          std::uint64_t directory_file, std::string &detail);
#endif

// Owns one exclusively-created, no-follow staging output. The concrete native
// handle remains private to the output module; source-copy code only streams
// validated bytes through this narrow writer boundary.
class ExclusiveStagedFileWriter final {
public:
  ExclusiveStagedFileWriter() = default;
  ExclusiveStagedFileWriter(const ExclusiveStagedFileWriter &) = delete;
  ExclusiveStagedFileWriter &operator=(const ExclusiveStagedFileWriter &) = delete;
  ~ExclusiveStagedFileWriter();

  [[nodiscard]] bool create(const std::filesystem::path &path, std::string &detail,
                            StagedFileKind kind = StagedFileKind::Private);
  [[nodiscard]] bool write(std::span<const char> bytes, std::string &detail);
  [[nodiscard]] bool close(std::string &detail) noexcept;

private:
#if defined(_WIN32)
  [[nodiscard]] bool is_open() const noexcept { return handle_ != nullptr; }
  void *handle_ = nullptr;
#else
  [[nodiscard]] bool is_open() const noexcept { return descriptor_ >= 0; }
  int descriptor_ = -1;
#endif
};

} // namespace nebula::cli
