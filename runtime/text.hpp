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

} // namespace nebula::rt

// Preserve the owning runtime ABI for first-class function values.
inline std::int64_t __nebula_rt_string_len(std::string value) {
  return nebula::rt::string_byte_count(value);
}

inline std::int64_t __nebula_rt_text_line_count(std::string value) {
  return nebula::rt::text_line_count(value);
}

inline std::int64_t __nebula_rt_text_ascii_word_count(std::string value) {
  return nebula::rt::text_ascii_word_count(value);
}
