#pragma once

#include <algorithm>
#include <cstdint>
#include <string>
#include <string_view>

namespace nebula::rt {

inline std::int64_t string_byte_count(std::string_view text) noexcept {
  return static_cast<std::int64_t>(text.size());
}

inline std::int64_t text_line_count(std::string_view text) noexcept {
  if (text.empty()) return 0;
  const auto terminated = std::count(text.begin(), text.end(), '\n');
  return static_cast<std::int64_t>(terminated) + (text.back() != '\n');
}

inline std::int64_t text_ascii_word_count(std::string_view text) noexcept {
  // Locale-independent. Non-ASCII bytes and embedded NUL are data.
  std::int64_t words = 0;
  bool in_word = false;
  for (char byte : text) {
    const bool space = byte == ' ' || (byte >= '\t' && byte <= '\r');
    words += !space && !in_word;
    in_word = !space;
  }
  return words;
}

inline bool append_utf8(std::string& out, std::uint32_t code_point) {
  if (code_point <= 0x7F) {
    out.push_back(static_cast<char>(code_point));
    return true;
  }
  if (code_point <= 0x7FF) {
    out.push_back(static_cast<char>(0xC0 | ((code_point >> 6) & 0x1F)));
    out.push_back(static_cast<char>(0x80 | (code_point & 0x3F)));
    return true;
  }
  if (code_point >= 0xD800 && code_point <= 0xDFFF) return false;
  if (code_point <= 0xFFFF) {
    out.push_back(static_cast<char>(0xE0 | ((code_point >> 12) & 0x0F)));
    out.push_back(static_cast<char>(0x80 | ((code_point >> 6) & 0x3F)));
    out.push_back(static_cast<char>(0x80 | (code_point & 0x3F)));
    return true;
  }
  if (code_point <= 0x10FFFF) {
    out.push_back(static_cast<char>(0xF0 | ((code_point >> 18) & 0x07)));
    out.push_back(static_cast<char>(0x80 | ((code_point >> 12) & 0x3F)));
    out.push_back(static_cast<char>(0x80 | ((code_point >> 6) & 0x3F)));
    out.push_back(static_cast<char>(0x80 | (code_point & 0x3F)));
    return true;
  }
  return false;
}

} // namespace nebula::rt
