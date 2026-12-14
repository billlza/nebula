#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <initializer_list>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>

namespace nebula::rt {

struct Bytes {
  std::string data;

  Bytes() = default;
  explicit Bytes(std::string value) : data(std::move(value)) {}
};

inline bool utf8_continuation_byte(unsigned char byte) {
  return (byte & 0xC0u) == 0x80u;
}

inline bool is_valid_utf8(std::string_view text) {
  std::size_t i = 0;
  while (i < text.size()) {
    const unsigned char lead = static_cast<unsigned char>(text[i]);
    if (lead <= 0x7Fu) {
      // Skip complete ASCII words without alignment assumptions. Stop
      // before the first multibyte sequence and validate it below.
      do {
        if (text.size() - i < sizeof(std::uint64_t)) break;
        std::uint64_t word;
        std::memcpy(&word, text.data() + i, sizeof(word));
        if ((word & 0x8080808080808080ULL) != 0) break;
        i += sizeof(word);
      } while (i < text.size());
      while (i < text.size() && static_cast<unsigned char>(text[i]) <= 0x7Fu) ++i;
      continue;
    }
    if (lead >= 0xC2u && lead <= 0xDFu) {
      if (i + 1 >= text.size()) return false;
      if (!utf8_continuation_byte(static_cast<unsigned char>(text[i + 1]))) return false;
      i += 2;
      continue;
    }
    if (lead == 0xE0u) {
      if (i + 2 >= text.size()) return false;
      const unsigned char b1 = static_cast<unsigned char>(text[i + 1]);
      const unsigned char b2 = static_cast<unsigned char>(text[i + 2]);
      if (b1 < 0xA0u || b1 > 0xBFu || !utf8_continuation_byte(b2)) return false;
      i += 3;
      continue;
    }
    if (lead >= 0xE1u && lead <= 0xECu) {
      if (i + 2 >= text.size()) return false;
      if (!utf8_continuation_byte(static_cast<unsigned char>(text[i + 1])) ||
          !utf8_continuation_byte(static_cast<unsigned char>(text[i + 2]))) {
        return false;
      }
      i += 3;
      continue;
    }
    if (lead == 0xEDu) {
      if (i + 2 >= text.size()) return false;
      const unsigned char b1 = static_cast<unsigned char>(text[i + 1]);
      const unsigned char b2 = static_cast<unsigned char>(text[i + 2]);
      if (b1 < 0x80u || b1 > 0x9Fu || !utf8_continuation_byte(b2)) return false;
      i += 3;
      continue;
    }
    if (lead >= 0xEEu && lead <= 0xEFu) {
      if (i + 2 >= text.size()) return false;
      if (!utf8_continuation_byte(static_cast<unsigned char>(text[i + 1])) ||
          !utf8_continuation_byte(static_cast<unsigned char>(text[i + 2]))) {
        return false;
      }
      i += 3;
      continue;
    }
    if (lead == 0xF0u) {
      if (i + 3 >= text.size()) return false;
      const unsigned char b1 = static_cast<unsigned char>(text[i + 1]);
      const unsigned char b2 = static_cast<unsigned char>(text[i + 2]);
      const unsigned char b3 = static_cast<unsigned char>(text[i + 3]);
      if (b1 < 0x90u || b1 > 0xBFu || !utf8_continuation_byte(b2) || !utf8_continuation_byte(b3)) {
        return false;
      }
      i += 4;
      continue;
    }
    if (lead >= 0xF1u && lead <= 0xF3u) {
      if (i + 3 >= text.size()) return false;
      if (!utf8_continuation_byte(static_cast<unsigned char>(text[i + 1])) ||
          !utf8_continuation_byte(static_cast<unsigned char>(text[i + 2])) ||
          !utf8_continuation_byte(static_cast<unsigned char>(text[i + 3]))) {
        return false;
      }
      i += 4;
      continue;
    }
    if (lead == 0xF4u) {
      if (i + 3 >= text.size()) return false;
      const unsigned char b1 = static_cast<unsigned char>(text[i + 1]);
      const unsigned char b2 = static_cast<unsigned char>(text[i + 2]);
      const unsigned char b3 = static_cast<unsigned char>(text[i + 3]);
      if (b1 < 0x80u || b1 > 0x8Fu || !utf8_continuation_byte(b2) || !utf8_continuation_byte(b3)) {
        return false;
      }
      i += 4;
      continue;
    }
    return false;
  }
  return true;
}

inline Bytes bytes_from_string(std::string s) {
  return Bytes{std::move(s)};
}

inline std::string bytes_to_string(const Bytes& b) {
  return b.data;
}

// Let generated calls preserve the value category of the argument. Keep
// bytes_to_string itself unambiguous for native callers taking its address.
inline std::string bytes_to_string_value(const Bytes& b) {
  return bytes_to_string(b);
}

inline std::string bytes_to_string_value(Bytes&& b) noexcept {
  return std::move(b.data);
}

inline bool bytes_equal_string(const Bytes& b, std::string_view text) {
  return b.data == text;
}

inline std::int64_t string_byte_count(std::string_view text) noexcept {
  return static_cast<std::int64_t>(text.size());
}

inline std::int64_t bytes_len(const Bytes& b) {
  return string_byte_count(b.data);
}

inline bool bytes_is_empty(const Bytes& b) {
  return b.data.empty();
}

inline Bytes bytes_concat(Bytes lhs, Bytes rhs) {
  if (lhs.data.empty()) return rhs;
  // std::string::append checks max_size before growing the destination.
  lhs.data.append(rhs.data);
  return lhs;
}

// All views remain valid through this call. Build one owning result, including
// when the same block is used more than once, and never sum lengths unchecked.
inline std::string join_string_views(std::initializer_list<std::string_view> parts) {
  std::string out;
  std::size_t total = 0;
  for (const auto part : parts) {
    if (part.size() > out.max_size() - total)
      throw std::length_error("byte concatenation exceeds the maximum string length");
    total += part.size();
  }
#if defined(__cpp_lib_string_resize_and_overwrite) && __cpp_lib_string_resize_and_overwrite >= 202110L
  // The checked sum is exact. Write into disjoint output storage without
  // growing the string or maintaining a terminator after every fragment.
  out.resize_and_overwrite(total, [parts, total](char* next, std::size_t) noexcept {
    for (const auto part : parts) {
      if (part.empty()) continue;
      std::char_traits<char>::copy(next, part.data(), part.size());
      next += part.size();
    }
    return total;
  });
#else
  out.reserve(total);
  for (const auto part : parts) out.append(part);
#endif
  return out;
}

inline Bytes bytes_concat_views(std::initializer_list<std::string_view> parts) {
  return Bytes{join_string_views(parts)};
}

template <typename... Parts>
inline Bytes bytes_concat_all(const Parts&... parts) {
  return bytes_concat_views({parts.data...});
}

inline bool bytes_equal(const Bytes& lhs, const Bytes& rhs) {
  return lhs.data == rhs.data;
}

} // namespace nebula::rt
