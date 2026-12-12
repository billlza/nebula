#include "runtime/nebula_runtime.hpp"

#include <array>
#include <cstdint>
#include <iostream>
#include <string>
#include <variant>

namespace {
using namespace nebula::rt;

template <class T>
bool equals(const Result<T, std::string>& result, const T& expected) {
  return result.ok && std::get<0>(result.data).value == expected;
}

bool check_width(std::size_t width) {
  std::string text = " \n{";
  for (std::size_t i = 0; i < width; ++i) {
    if (i != 0) text += ",\n";
    text += (i % 2 == 0 ? "\"long_field_name_for_lookup_" : "\"long_field_name_for_\\u006cookup_");
    text += std::to_string(i) + "\" : \t" + std::to_string(i) + " \r";
  }
  text += "} \t";
  const auto parsed = json_parse(text);
  if (!parsed.ok) return false;
  const auto& doc = std::get<0>(parsed.data).value;
  const auto& fields = doc.object_fields;
  if (fields.count != std::min(width, kJsonInlineObjectFieldLimit) ||
      fields.complete != (width <= kJsonInlineObjectFieldLimit) ||
      doc.has_object_fields != fields.complete || json_stringify(doc) != text) return false;
  for (std::size_t i = 0; i < width; ++i) {
    const auto key = "long_field_name_for_lookup_" + std::to_string(i);
    const auto expected = static_cast<std::int64_t>(i);
    if (!equals(json_get_int(doc, key), expected)) return false;
    const auto child = json_get_value(doc, key);
    if (!child.ok || !equals(json_as_int(std::get<0>(child.data).value), expected)) return false;
    if (json_get_string(doc, key).ok || json_get_bool(doc, key).ok) return false;
  }
  return !json_get_value(doc, "absent").ok;
}

bool check_builder_boundary() {
  const auto padded = json_parse(" \r\"eight\\n\"\t ");
  if (!padded.ok) return false;
  const auto doc = json_object9(
      "a", json_bool_value(true), "b", json_null_value(), "c", json_int_value(0),
      "d", json_int_value(1), "e", json_int_value(2), "f", json_int_value(3),
      "g", json_int_value(4), "h", std::get<0>(padded.data).value,
      "i", json_array1(json_object1("child", json_string_value("end"))));
  if (!equals(json_get_string(doc, "h"), std::string("eight\n"))) return false;
  const auto array = json_get_value(doc, "i");
  if (!array.ok) return false;
  const auto item = json_array_get(std::get<0>(array.data).value, 0);
  return item.ok && equals(json_get_string(std::get<0>(item.data).value, "child"), std::string("end"));
}

} // namespace

int main() {
  for (const auto width : std::array<std::size_t, 8>{0, 1, 5, 7, 8, 9, 16, 64}) {
    if (!check_width(width)) {
      std::cerr << "JSON field index mismatch at object width " << width << '\n';
      return 1;
    }
  }
  if (!check_builder_boundary()) {
    std::cerr << "JSON lookup lost a nested value at the inline field boundary\n";
    return 1;
  }
  return 0;
}
