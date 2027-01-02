#pragma once

#include <array>
#include <cstdint>
#include <string>
#include <string_view>

namespace nebula::cli::lease_detail {

inline constexpr std::string_view kLeasePrefix = ".nebula-exec-";
inline constexpr char kManagedRunVersion[] = "nebula-run-auto-v1";
inline constexpr char kExplicitRunVersion[] = "nebula-run-v1";
inline constexpr std::string_view kNonceDigits = "0123456789abcdef";

inline std::string private_lease_name(std::uint64_t nonce, std::uint64_t sequence,
                                      std::uint64_t attempt, std::string_view suffix) {
  std::array<char, 16U> encoded{};
  for (std::size_t index = 0U; index < encoded.size(); ++index) {
    const std::size_t shift = (encoded.size() - 1U - index) * 4U;
    encoded[index] = kNonceDigits[(nonce >> shift) & 0x0fU];
  }
  return std::string(kLeasePrefix) + std::string(encoded.data(), encoded.size()) + "-" +
         std::to_string(sequence) + "-" + std::to_string(attempt) + std::string(suffix);
}

// Native include directories can contain arbitrary files. Reject private
// execution artifacts at the publish boundary, including on a different OS.
inline bool private_execution_filename(std::string_view name) {
  const auto snapshot = [&](std::string_view version) {
    return name.starts_with('.') && name.size() > version.size() + 2 && name.ends_with(version) &&
           name[name.size() - version.size() - 1] == '.';
  };
  if (snapshot(kManagedRunVersion) || snapshot(kExplicitRunVersion))
    return true;
  if (!name.starts_with(kLeasePrefix))
    return false;
  name.remove_prefix(kLeasePrefix.size());
  return name.size() > 17 && name[16] == '-' &&
         name.substr(0, 16).find_first_not_of(kNonceDigits) == std::string_view::npos;
}

} // namespace nebula::cli::lease_detail
