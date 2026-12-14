#include "runtime/json_encoding.hpp"
#include "runtime/nebula_runtime.hpp"

#include <array>
#include <cstdint>
#include <iostream>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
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

bool check_wire_fields() {
  using namespace std::string_view_literals;
  using json_wire::encoded;
  using json_wire::string_field;
  constexpr auto value = "a\0\"\\\r\n\t"sv;
  const auto wire = json_wire::encode({
      encoded(R"({"name":)"), string_field(value),
      encoded(R"(,"items":)"), encoded(" [1, 2] "),
      encoded(R"(,"empty":)"), string_field(""),
      encoded(R"(,"copy":)"), string_field(value), encoded("}")});
  constexpr auto expected =
      R"({"name":"a\u0000\"\\\r\n\t","items": [1, 2] ,"empty":"","copy":"a\u0000\"\\\r\n\t"})";
  if (wire != expected) return false;
  const auto parsed = json_parse(wire);
  if (!parsed.ok) return false;
  const auto& object = result_ok_ref(parsed);
  return equals(json_get_string(object, "name"), std::string(value)) &&
         equals(json_get_string(object, "copy"), std::string(value));
}

bool check_string_escaping() {
  constexpr std::array<std::string_view, 32> controls{
      "\\u0000", "\\u0001", "\\u0002", "\\u0003", "\\u0004", "\\u0005", "\\u0006", "\\u0007",
      "\\b", "\\t", "\\n", "\\u000b", "\\f", "\\r", "\\u000e", "\\u000f",
      "\\u0010", "\\u0011", "\\u0012", "\\u0013", "\\u0014", "\\u0015", "\\u0016", "\\u0017",
      "\\u0018", "\\u0019", "\\u001a", "\\u001b", "\\u001c", "\\u001d", "\\u001e", "\\u001f"};
  for (unsigned byte = 0; byte < 256; ++byte) {
    std::string token(1, static_cast<char>(byte));
    if (byte < controls.size()) token = controls[byte];
    if (byte == '"') token = "\\\"";
    if (byte == '\\') token = "\\\\";
    for (std::size_t pos = 0; pos < 25; ++pos) {
      const std::string prefix(pos, 'a');
      const std::string suffix(24 - pos, 'b');
      const std::string input = prefix + static_cast<char>(byte) + suffix;
      const std::string expected = prefix + token + suffix;
      auto value = json_string_value(input);
      if (value.text != '"' + expected + '"' ||
          value.parsed.string_needs_decode != (token.size() != 1)) return false;
      if (byte < 128 && !equals(json_as_string(value), input)) return false;
    }
  }
  for (std::size_t length = 0; length < 34; ++length) {
    const std::string plain(length, 'x');
    std::string out = "prior:";
    if (json_append_escaped_string(out, plain) || out != "prior:" + plain) return false;
    const auto value = json_string_value(plain + "\n\t\r\\\"\b\f");
    if (value.text != '"' + plain + "\\n\\t\\r\\\\\\\"\\b\\f\"") return false;
  }
  const std::string unicode = "héllo 世界 🪐";
  std::string same = "header:" + unicode + "\n" + std::string(100, 'x') + '"';
  const auto original = same;
  return json_append_escaped_string(same, std::string_view(same).substr(7)) &&
         same == original + unicode + "\\n" + std::string(100, 'x') + "\\\"";
}

bool check_reused_inputs() {
  const std::string key = "line\n\"\\";
  const std::string text = std::string(4096, 'x') + '\0' + "end";
  const auto value = json_string_value(text);
  const auto object = json_object4(key, value, "b", value, "c", value, "d", value);
  if (object.text != json_object4_text(key, value, "b", value, "c", value, "d", value) ||
      !equals(json_get_string(object, key), text)) return false;
  auto builder = json_array_builder();
  if (json_array_build(builder).text != "[]" || json_array0().text != "[]") return false;
  for (int i = 0; i < 3; ++i) builder = json_array_push(std::move(builder), object);
  const auto array = json_array_build(builder);
  if (array.text != json_array3(object, object, object).text ||
      array.text != json_array_build(builder).text || !equals(json_array_len(array), std::int64_t{3}))
    return false;
  const auto last = json_array_get(array, 2);
  if (!last.ok || !equals(json_get_string(std::get<0>(last.data).value, "d"), text)) return false;
  return equals(json_as_string(value), text) && equals(json_get_string(object, "b"), text);
}

bool check_structured_values() {
  JsonStructuredValue string, integer, boolean, object;
  string.kind = JsonValueKind::String;
  string.string_value = "line\nend";
  integer.kind = JsonValueKind::Int;
  integer.int_value = 347;
  boolean.kind = JsonValueKind::Bool;
  boolean.bool_value = true;
  const auto text = make_structured_json_value(string);
  const auto number = make_structured_json_value(integer);
  const auto flag = make_structured_json_value(boolean);
  if (json_stringify(text) != "\"line\\nend\"" || !equals(json_as_string(text), string.string_value))
    return false;
  const auto indexed = json_object3("s", text, "n", number, "b", flag);
  if (!equals(json_get_string(indexed, "s"), string.string_value) ||
      !equals(json_get_int(indexed, "n"), integer.int_value) ||
      !equals(json_get_bool(indexed, "b"), true)) return false;
  object.kind = JsonValueKind::Object;
  if (!json_structured_object_push(object, "s", text) ||
      !json_structured_object_push(object, "n", number) ||
      !json_structured_object_push(object, "b", flag)) return false;
  const auto nested = make_structured_json_value(object);
  const auto array = json_array2(text, nested);
  const auto item = json_array_get(array, 1);
  return item.ok && nested.text == indexed.text &&
         equals(json_get_string(nested, "s"), string.string_value) &&
         equals(json_get_int(std::get<0>(item.data).value, "n"), integer.int_value);
}

bool check_invalid_construction() {
  JsonStructuredValue missing;
  missing.kind = JsonValueKind::Object;
  for (const auto count : {1U, static_cast<unsigned>(missing.object_fields.size() + 1)}) {
    missing.object_count = static_cast<std::uint8_t>(count);
    try {
      (void)make_structured_json_value(missing);
      return false;
    } catch (const std::invalid_argument& error) {
      if (std::string_view(error.what()).empty()) return false;
    }
  }
  auto size = std::numeric_limits<std::size_t>::max() - 1;
  count_json_bytes(size, 1);
  try {
    count_json_bytes(size, 1);
    return false;
  } catch (const std::length_error&) {
    return size == std::numeric_limits<std::size_t>::max();
  }
}

bool check_unicode_escapes() {
  const std::string expected = std::string("A\0", 2) + "é界🪐";
  constexpr std::string_view escaped = R"(\u0041\u0000\u00e9\u754C\uD83E\uDe90)";
  std::string decoded;
  if (!decode_json_string_content(escaped, decoded) || decoded != expected) return false;
  const auto doc = json_parse(
      R"({"\u0041\u0000\u00e9\u754C\uD83E\uDe90":"\ud83e\ude90","x":1})");
  if (!doc.ok) return false;
  const auto& object = std::get<0>(doc.data).value;
  if (!equals(json_get_string(object, expected), std::string("🪐")) ||
      !equals(json_get_int(object, "x"), std::int64_t{1}) ||
      json_get_string(object, "A").ok) return false;

  for (const std::string_view invalid : {
           R"(\u)", R"(\u123)", R"(\u12g0)", R"(\udc00)", R"(\udfff)",
           R"(\ud800)", R"(\udbff\u0000)", R"(\udbff\uD800)", R"(\ud800\n)",
           R"(\uD800 \uDC00)", R"(\uD800\u00)", R"(\uD800\uDEAg)"}) {
    if (decode_json_string_content(invalid, decoded)) return false;
    const auto quoted = "\"" + std::string(invalid) + "\"";
    if (json_parse(quoted).ok || json_parse("{" + quoted + ":0}").ok) return false;
  }
  return true;
}

bool check_embedded_object_index() {
  constexpr std::string_view envelope =
      R"({"payload":{"\u0061":1,"b":2,"c":3,"d":4,"e":5,"f":6,"g":7,"h":[1,2],)"
      R"( "n\u0061me":"line\nend","a":99,"flag":false},"outside":true})";
  JsonCursor cursor(envelope);
  cursor.set_pos(envelope.find('{', 1));
  JsonObjectIndex index;
  if (!parse_json_object(cursor, &index) || index.complete ||
      index.count != kJsonInlineObjectFieldLimit) return false;
  const auto first = json_lookup_object_field(envelope, index, "a");
  const auto name = json_lookup_object_field(envelope, index, "name");
  const auto flag = json_lookup_object_field(envelope, index, "flag");
  if (!first || first->kind != JsonValueKind::Int || first->int_value != 1 ||
      !name || name->kind != JsonValueKind::String || !name->string_needs_decode ||
      envelope.substr(name->raw_start, name->raw_end - name->raw_start) != R"("line\nend")" ||
      !flag || flag->kind != JsonValueKind::Bool || flag->bool_value ||
      json_lookup_object_field(envelope, index, "outside")) return false;

  const JsonValue raw{R"( {"label":"raw"} )"};
  return equals(json_get_string(raw, "label"), std::string("raw")) &&
         !json_get_string(raw, "absent").ok;
}

bool check_array_snapshots() {
  auto builder = json_array_builder();
  std::weak_ptr<const JsonStructuredValue> input;
  {
    JsonStructuredValue text;
    text.kind = JsonValueKind::String;
    text.string_value = std::string("a\0b\nc", 5);
    const auto value = make_structured_json_value(std::move(text));
    input = value.structured;
    if (input.expired()) return false;
    builder = json_array_push(std::move(builder), value);
    if (!equals(json_as_string(value), std::string("a\0b\nc", 5))) return false;
  }
  if (!input.expired()) {
    std::cerr << "JSON array builder retained the source object graph\n";
    return false;
  }

  const auto padded = json_parse(" \r -9223372036854775808 \t");
  if (!padded.ok) return false;
  builder = json_array_push(std::move(builder), result_ok_ref(padded));
  const auto before = json_array_build(builder);
  const auto branch = json_array_push(builder, json_bool_value(false));
  auto nested = json_array1(json_object1("k", json_string_value(std::string(65536, 'x'))));
  builder = json_array_push(std::move(builder), nested);
  nested = json_null_value();
  const auto after = json_array_build(std::move(builder));
  if (before.text != "[\"a\\u0000b\\nc\", \r -9223372036854775808 \t]" ||
      !equals(json_array_len(before), std::int64_t{2}) ||
      !equals(json_array_len(after), std::int64_t{3}) ||
      json_array_get(before, -1).ok || json_array_get(before, 2).ok)
    return false;
  const auto first = json_array_get(after, 0);
  const auto minimum = json_lookup_array_item_indexed(after, 1);
  const auto last = json_array_get(json_array_build(branch), 2);
  if (!first.ok || !equals(json_as_string(result_ok_ref(first)), std::string("a\0b\nc", 5)) ||
      !minimum || minimum->raw != "-9223372036854775808" ||
      minimum->view.kind != JsonValueKind::Int ||
      minimum->view.int_value != std::numeric_limits<std::int64_t>::min() ||
      !last.ok || !equals(json_as_bool(result_ok_ref(last)), false))
    return false;
  const auto array = json_array_get(after, 2);
  if (!array.ok) return false;
  const auto object = json_array_get(result_ok_ref(array), 0);
  return object.ok && equals(json_get_string(result_ok_ref(object), "k"), std::string(65536, 'x'));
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
  if (!check_wire_fields()) {
    std::cerr << "JSON field encoding changed escaped strings or serialized fragments\n";
    return 1;
  }
  if (!check_string_escaping()) {
    std::cerr << "JSON string escaping or decode marker changed\n";
    return 1;
  }
  if (!check_reused_inputs()) {
    std::cerr << "JSON construction lost reused or escaped values\n";
    return 1;
  }
  if (!check_structured_values() || !check_invalid_construction()) {
    std::cerr << "JSON construction did not preserve structured values or reject invalid input\n";
    return 1;
  }
  for (const auto width : std::array<std::size_t, 8>{0, 1, 5, 7, 8, 9, 16, 64}) {
    if (!check_width(width)) {
      std::cerr << "JSON field index mismatch at object width " << width << '\n';
      return 1;
    }
  }
  if (!check_unicode_escapes()) {
    std::cerr << "JSON Unicode escapes differ between field names, values and direct decoding\n";
    return 1;
  }
  if (!check_embedded_object_index()) {
    std::cerr << "JSON lookup lost an embedded field or crossed the object boundary\n";
    return 1;
  }
  if (!check_array_snapshots()) {
    std::cerr << "JSON array snapshot or element index changed\n";
    return 1;
  }
  if (!check_builder_boundary()) {
    std::cerr << "JSON lookup lost a nested value at the inline field boundary\n";
    return 1;
  }
  return 0;
}
