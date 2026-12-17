#pragma once

#include "cli/utf8_scalar.hpp"

#include <charconv>
#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <system_error>

namespace nebula::cli::project_detail {

// Skip each escape as a pair. A closing quote after an even number of
// backslashes must still terminate the string before a comma or comment.
inline std::size_t unquoted_delimiter(std::string_view text, char delimiter,
                                      std::size_t start = 0) {
  bool quoted = false;
  for (std::size_t i = start; i < text.size(); ++i) {
    if (quoted && text[i] == '\\' && i + 1 < text.size()) {
      ++i;
    } else if (text[i] == '"') {
      quoted = !quoted;
    } else if (!quoted && text[i] == delimiter) {
      return i;
    }
  }
  return text.size();
}

// Existing Windows manifests can use native absolute paths, such as
// C:\Users\name or \\server\share. A doubled drive separator or four
// leading backslashes instead denotes an escaped path.
inline bool native_windows_dependency_path(std::string_view value) {
  if (value.size() < 3)
    return false;
  const bool drive = (value[0] >= 'A' && value[0] <= 'Z') || (value[0] >= 'a' && value[0] <= 'z');
  if (drive && value[1] == ':' && value[2] == '\\')
    return value.size() == 3 || value[3] != '\\';
  if (!value.starts_with(R"(\\)") || value[2] == '\\')
    return false;
  const auto share = value.find('\\', 2);
  return share != std::string_view::npos && share + 1 < value.size() && value[share + 1] != '\\';
}

// Decode the contents of a quoted, single-line dependency path exactly once.
// Keep the original on failure. Escaped controls cannot be replayed as paths
// by the line-oriented lockfile writer.
[[nodiscard]] inline bool decode_dependency_path(std::string &value) {
  if (value.find('\0') != std::string::npos)
    return false;
  if (value.find('\\') == std::string::npos)
    return value.find('"') == std::string::npos;
#if defined(_WIN32)
  if (native_windows_dependency_path(value))
    return value.find('"') == std::string::npos;
#endif

  std::string decoded;
  decoded.reserve(value.size());
  std::string_view remaining(value);
  while (!remaining.empty()) {
    const char ch = remaining.front();
    remaining.remove_prefix(1);
    if (ch == '"')
      return false;
    if (ch != '\\') {
      decoded += ch;
      continue;
    }
    if (remaining.empty())
      return false;
    const char escape = remaining.front();
    remaining.remove_prefix(1);
    if (escape == '\\' || escape == '"') {
      decoded += escape;
      continue;
    }
    if (escape != 'u' && escape != 'U' && escape != 'x')
      return false;
    const std::size_t width = escape == 'u' ? 4U : escape == 'U' ? 8U : 2U;
    if (remaining.size() < width)
      return false;
    const char *end = remaining.data() + width;
    std::uint32_t scalar = 0;
    const auto parsed = std::from_chars(remaining.data(), end, scalar, 16);
    if (parsed.ec != std::errc{} || parsed.ptr != end || scalar < 0x20 || scalar == 0x7f ||
        scalar > 0x10ffff || (scalar >= 0xd800 && scalar <= 0xdfff))
      return false;
    append_utf8(decoded, scalar);
    remaining.remove_prefix(width);
  }
  value.swap(decoded);
  return true;
}

} // namespace nebula::cli::project_detail
