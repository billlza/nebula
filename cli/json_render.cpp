#include "cli/json.hpp"

#include <array>
#include <charconv>
#include <cmath>
#include <stdexcept>
#include <type_traits>

namespace nebula::cli::json {
namespace {

void append_quoted(std::string& out, std::string_view text) {
  out.push_back('"');
  std::size_t start = 0;
  for (std::size_t i = 0; i < text.size(); ++i) {
    const auto ch = static_cast<unsigned char>(text[i]);
    if (ch >= 0x20 && ch != '"' && ch != '\\') continue;
    if (start != i) out.append(text.substr(start, i - start));
    switch (ch) {
    case '\\': out += "\\\\"; break;
    case '"': out += "\\\""; break;
    case '\b': out += "\\b"; break;
    case '\f': out += "\\f"; break;
    case '\n': out += "\\n"; break;
    case '\r': out += "\\r"; break;
    case '\t': out += "\\t"; break;
    default:
      constexpr char digits[] = "0123456789abcdef";
      out += "\\u00";
      out.push_back(digits[ch >> 4]);
      out.push_back(digits[ch & 0x0F]);
    }
    start = i + 1;
  }
  out.append(text.substr(start));
  out.push_back('"');
}

template <class T>
void append_number(std::string& out, T value) {
  if constexpr (std::is_floating_point_v<T>) {
    if (!std::isfinite(value)) throw std::invalid_argument("non-finite JSON number");
  }
  std::array<char, 64> buffer;
  const auto [end, error] = std::to_chars(buffer.data(), buffer.data() + buffer.size(), value);
  if (error != std::errc{}) throw std::runtime_error("cannot format JSON number");
  const std::string_view token(buffer.data(), static_cast<std::size_t>(end - buffer.data()));
  out.append(token);
  if constexpr (std::is_floating_point_v<T>) {
    // Keep whole doubles (including -0.0) distinct from integer tokens.
    if (token.find_first_of(".eE") == std::string_view::npos) out += ".0";
  }
}

void render_into(std::string& out, const Value& value) {
  if (value.is_null()) {
    out += "null";
  } else if (const auto* ptr = value.as_bool()) {
    out += *ptr ? "true" : "false";
  } else if (const auto* ptr = value.as_int()) {
    append_number(out, *ptr);
  } else if (const auto* ptr = value.as_double()) {
    append_number(out, *ptr);
  } else if (const auto* ptr = value.as_string()) {
    append_quoted(out, *ptr);
  } else if (const auto* ptr = value.as_array()) {
    out.push_back('[');
    for (std::size_t i = 0; i < ptr->size(); ++i) {
      if (i) out.push_back(',');
      render_into(out, (*ptr)[i]);
    }
    out.push_back(']');
  } else {
    const auto& obj = std::get<Value::Object>(value.storage);
    out.push_back('{');
    bool first = true;
    for (const auto& [key, child] : obj) {
      if (!first) out.push_back(',');
      first = false;
      append_quoted(out, key);
      out.push_back(':');
      render_into(out, child);
    }
    out.push_back('}');
  }
}

} // namespace

std::string render_compact(const Value& value) {
  std::string out;
  render_into(out, value);
  return out;
}

} // namespace nebula::cli::json
