#pragma once

#include <filesystem>
#include <string>
#include <string_view>

namespace nebula::cli {

enum class FileUpdate { Failed, Unchanged, Written };

// Install a complete new file. Never replace another writer's output.
[[nodiscard]] bool create_file_atomically(const std::filesystem::path &path,
                                          std::string_view payload, std::string &detail);

// Publish a complete sibling staging file in a single rename. The caller owns
// the parent directory. This does not serialize competing writers or guarantee
// persistence of the directory entry across power loss.
[[nodiscard]] bool replace_file_atomically(const std::filesystem::path &path,
                                            std::string_view payload, std::string &detail);

// Stage a complete replacement, then check that the existing regular file
// still contains the expected bytes before publishing. This detects edits
// observed at that check, without claiming a lock against concurrent writers.
[[nodiscard]] bool replace_matching_file_atomically(const std::filesystem::path &path,
                                                     std::string_view expected,
                                                     std::string_view payload, std::string &detail);

// Preserve identical files (including identity and timestamps), reject
// non-regular inputs and replace a changed file without truncating readers.
[[nodiscard]] FileUpdate update_file_atomically(const std::filesystem::path &path,
                                                 std::string_view payload, std::string &detail);

} // namespace nebula::cli
