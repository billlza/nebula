#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <functional>
#include <initializer_list>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nebula::rt {

enum class JsonValueKind : std::uint8_t {
  Unknown,
  String,
  Int,
  Bool,
  Null,
  Object,
  Array,
};

struct JsonValueView {
  std::size_t raw_start = 0;
  std::size_t raw_end = 0;
  std::int64_t int_value = 0;
  JsonValueKind kind = JsonValueKind::Unknown;
  bool string_needs_decode = false;
  bool bool_value = false;
};

struct JsonObjectField {
  std::size_t key_start = 0;
  std::size_t key_end = 0;
  bool key_needs_decode = false;
  JsonValueView value;
};

inline constexpr std::size_t kJsonInlineObjectFieldLimit = 8;

struct JsonObjectIndex {
  std::array<JsonObjectField, kJsonInlineObjectFieldLimit> fields{};
  std::uint8_t count = 0;
  bool complete = true;

  void reset() {
    count = 0;
    complete = true;
  }

  void mark_incomplete() {
    // Keep the indexed prefix. Lookups resume after its last value.
    complete = false;
  }

  bool push_back(JsonObjectField field) {
    if (!complete) return false;
    if (count >= fields.size()) {
      mark_incomplete();
      return false;
    }
    fields[count] = std::move(field);
    count = static_cast<std::uint8_t>(count + 1);
    return true;
  }
};

struct JsonArrayIndex {
  std::vector<JsonValueView> items;
};

inline JsonValueView json_relative_view(JsonValueView view, std::size_t start) {
  view.raw_end -= start;
  view.raw_start = 0;
  return view;
}

inline JsonValueView json_shifted_view(JsonValueView value, std::size_t offset) {
  value.raw_start += offset;
  value.raw_end += offset;
  return value;
}

inline JsonValueView json_embedded_view(const JsonValueView& parsed, std::size_t start, std::size_t end) {
  // Retain the token boundaries inside parsed text with leading or trailing whitespace.
  if (parsed.kind != JsonValueKind::Unknown) {
    return json_shifted_view(parsed, start);
  }
  JsonValueView view = parsed;
  view.raw_start = start;
  view.raw_end = end;
  return view;
}

// Skip a complete word only if all eight bytes are ordinary JSON string data.
// Subtraction sets a high bit for a byte below the threshold. A borrow can
// flag an extra lane only if a previous byte already requires escaping.
inline bool json_plain_word(std::string_view text) {
  if (text.size() < sizeof(std::uint64_t)) return false;
  std::uint64_t word;
  std::memcpy(&word, text.data(), sizeof(word));
  constexpr std::uint64_t ones = 0x0101010101010101ULL;
  constexpr std::uint64_t high = 0x8080808080808080ULL;
  const auto quote = word ^ ('"' * ones);
  const auto slash = word ^ ('\\' * ones);
  const auto control = (word - 0x20 * ones) & ~word;
  const auto quoted = ((quote - ones) & ~quote) | ((slash - ones) & ~slash);
  return ((control | quoted) & high) == 0;
}

inline bool json_needs_escape(unsigned char ch) {
  return ch < 0x20 || ch == '"' || ch == '\\';
}

inline bool json_append_escaped_range(std::string& out, std::string_view text) {
  bool escaped = false;
  std::size_t i = 0;
  while (i < text.size()) {
    if (!json_needs_escape(static_cast<unsigned char>(text[i]))) {
      const auto start = i++;
      while (json_plain_word(text.substr(i)))
        i += sizeof(std::uint64_t);
      while (i < text.size() && !json_needs_escape(static_cast<unsigned char>(text[i]))) ++i;
      out.append(text.data() + start, i - start);
      if (i == text.size()) break;
    }
    escaped = true;
    const auto ch = static_cast<unsigned char>(text[i++]);
    switch (ch) {
    case '\\': out += "\\\\"; break;
    case '"': out += "\\\""; break;
    case '\b': out += "\\b"; break;
    case '\f': out += "\\f"; break;
    case '\n': out += "\\n"; break;
    case '\r': out += "\\r"; break;
    case '\t': out += "\\t"; break;
    default: {
      constexpr char digits[] = "0123456789abcdef";
      const char escaped[] = {'\\', 'u', '0', '0', digits[ch >> 4], digits[ch & 15]};
      out.append(escaped, sizeof(escaped));
      break;
    }
    }
  }
  return escaped;
}

inline bool json_append_escaped_string(std::string& out, std::string_view text) {
  // Preserve the source when an append would invalidate a view into out.
  const std::less<const char*> before;
  if (!text.empty() && !before(text.data(), out.data()) &&
      before(text.data(), out.data() + out.size())) [[unlikely]] {
    return json_append_escaped_range(out, std::string(text));
  }
  return json_append_escaped_range(out, text);
}

// Build one owning result from borrowed parts. The views only need to remain
// valid until encode returns. Only JSON syntax, numbers, booleans and values
// already serialized by the caller belong in encoded().
namespace json_wire {

struct Part {
  enum class Format { Encoded, String } format;
  std::string_view text;
};

constexpr Part encoded(std::string_view text) { return {Part::Format::Encoded, text}; }
constexpr Part string_field(std::string_view text) { return {Part::Format::String, text}; }

inline std::string encode(std::initializer_list<Part> parts) {
  std::string out;
  // Count the complete schema, field bytes and quotes. Escapes can grow it.
  std::size_t size = 0;
  for (const auto& part : parts) {
    const std::size_t quotes = part.format == Part::Format::String ? 2 : 0;
    if (quotes > out.max_size() - size || part.text.size() > out.max_size() - size - quotes)
      throw std::length_error("JSON output exceeds string capacity");
    size += quotes + part.text.size();
  }
  out.reserve(size);
  for (const auto& part : parts) {
    if (part.format == Part::Format::Encoded) {
      out.append(part.text);
      continue;
    }
    out.push_back('"');
    json_append_escaped_string(out, part.text);
    out.push_back('"');
  }
  return out;
}

} // namespace json_wire
} // namespace nebula::rt
