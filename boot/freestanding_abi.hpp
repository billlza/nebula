#pragma once

#include <algorithm>
#include <cstddef>
#include <string_view>

namespace nebula::boot {

// Separate from the protocol-owned, argument-free payload entry. Keep symbol
// versioning and spelling identical at emission and at the ELF trust boundary.
inline constexpr std::string_view kScalarPrefix = "nebula_uos_v1_";
inline constexpr std::size_t kMaxScalarExports = 64;
inline constexpr std::size_t kMaxRegisterArguments = 6;

inline bool scalar_export_name(std::string_view name) {
  const auto letter = [](char c) {
    return c == '_' || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
  };
  return !name.empty() && name.size() <= 96 && letter(name.front()) &&
         std::all_of(name.begin(), name.end(),
                     [&](char c) { return letter(c) || (c >= '0' && c <= '9'); });
}

inline bool scalar_export_symbol(std::string_view symbol) {
  if (!symbol.starts_with(kScalarPrefix))
    return false;
  symbol.remove_prefix(kScalarPrefix.size());
  if (symbol.size() < 5 || symbol[1] != '_' ||
      (symbol[0] != 'i' && symbol[0] != 'b' && symbol[0] != 'v'))
    return false;
  symbol.remove_prefix(2);
  const auto split = symbol.find('_');
  if (!split || split > kMaxRegisterArguments)
    return false;
  const auto args = symbol.substr(0, split);
  return (args == "n" || args.find_first_not_of("ib") == std::string_view::npos) &&
         scalar_export_name(symbol.substr(split + 1));
}

} // namespace nebula::boot
