#pragma once

#include <array>
#include <charconv>
#include <cmath>
#include <stdexcept>
#include <string>
#include <string_view>

namespace nebula::codegen::detail {

inline std::string escape_string(std::string_view s) {
  std::string out;
  out.reserve(s.size() + 2);
  for (char c : s) {
    switch (c) {
    case '\\': out += "\\\\"; break;
    case '"': out += "\\\""; break;
    case '\n': out += "\\n"; break;
    case '\r': out += "\\r"; break;
    case '\t': out += "\\t"; break;
    case '\0': out += "\\000"; break;
    default: out.push_back(c); break;
    }
  }
  return out;
}

inline std::string float_literal(double value) {
  // Scientific notation keeps whole-valued Float literals floating even
  // under C++ auto deduction. The shortest round-trip form preserves bits.
  if (!std::isfinite(value)) throw std::invalid_argument("non-finite Float literal");
  std::array<char, 64> text;
  const auto [end, error] = std::to_chars(text.data(), text.data() + text.size(), value,
                                          std::chars_format::scientific);
  if (error != std::errc{}) throw std::runtime_error("cannot encode Float literal");
  return std::string(text.data(), end);
}

enum class StringForm { Owned, View };

inline std::string string_literal(std::string_view value, StringForm form = StringForm::Owned) {
  // Spell the size explicitly so a zero byte cannot truncate a value.
  std::string out = form == StringForm::Owned ? "std::string(\"" : "std::string_view(\"";
  out += escape_string(value);
  out += "\", ";
  out += std::to_string(value.size());
  out += ")";
  return out;
}

} // namespace nebula::codegen::detail
