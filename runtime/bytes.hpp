#pragma once

#include <cstddef>
#include <cstdint>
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

inline Bytes bytes_from_string(std::string s) {
  return Bytes{std::move(s)};
}

inline std::string bytes_to_string(const Bytes& b) {
  return b.data;
}

inline bool bytes_equal_string(const Bytes& b, std::string_view text) {
  return b.data == text;
}

inline std::int64_t bytes_len(const Bytes& b) {
  return static_cast<std::int64_t>(b.data.size());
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
