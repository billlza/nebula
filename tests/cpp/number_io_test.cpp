#include "cli/json.hpp"
#include "frontend/lexer.hpp"
#include "frontend/parser.hpp"

#include <array>
#include <bit>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <locale>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <variant>

namespace {
namespace json = nebula::cli::json;

struct GroupedNumbers : std::numpunct<char> {
  char do_decimal_point() const override { return ','; }
  char do_thousands_sep() const override { return '.'; }
  std::string do_grouping() const override { return "\3"; }
};

void require(bool ok, std::string_view message) {
  if (!ok) throw std::runtime_error(std::string(message));
}

void check_floats() {
  const std::array values = {
      0.0, -0.0, 1.0, 1.2345678901234567, -12345678.125,
      std::numeric_limits<double>::denorm_min(), std::numeric_limits<double>::min(),
      std::numeric_limits<double>::max(), std::numeric_limits<double>::lowest()};
  for (double value : values) {
    const auto text = json::render_compact(json::Value(value));
    const auto parsed = json::parse(text);
    require(parsed && parsed->is_double(), "JSON Float changed kind or failed to parse");
    require(std::bit_cast<std::uint64_t>(value) ==
                std::bit_cast<std::uint64_t>(*parsed->as_double()),
            "JSON Float changed bits");
  }
  const auto fraction = json::parse("123.45e2");
  require(fraction && fraction->is_double() && *fraction->as_double() == 12345.0,
          "JSON fraction was truncated");
  for (const auto token : {"1e309", "1e-400", "1.", "1e+", "+1", "01", "NaN", "-Infinity"}) {
    json::ParseError error;
    require(!json::parse(token, &error) && !error.message.empty(), "accepted invalid JSON number");
  }
  for (double value : {std::numeric_limits<double>::infinity(),
                       -std::numeric_limits<double>::infinity(),
                       std::numeric_limits<double>::quiet_NaN()}) {
    bool rejected = false;
    try {
      (void)json::render_compact(json::Value(value));
    } catch (const std::invalid_argument&) {
      rejected = true;
    }
    require(rejected, "rendered non-finite JSON number");
  }
}

void check_document() {
  const std::string text =
      R"({"a\n":[null,true,false,-9223372036854775808,9223372036854775807,12.5,"a\u0000\"\\"]})";
  const auto document = json::parse(text);
  require(document && json::render_compact(*document) == text, "JSON document changed");
  std::string controls;
  for (int i = 0; i < 32; ++i) controls.push_back(static_cast<char>(i));
  for (const auto& key : {std::string{}, controls, controls + "\"\\", "a" + controls + "z"}) {
    const json::Value value(json::Value::Object{{key, json::Value(key)}});
    const auto output = json::render_compact(value);
    for (const unsigned char byte : output) {
      require(byte >= 0x20, "unescaped control character");
    }
    const auto parsed = json::parse(output);
    const auto* member = parsed ? json::object_get(*parsed, key) : nullptr;
    require(member && member->as_string() && *member->as_string() == key,
            "quoted key or value did not round-trip");
  }
  for (const auto token : {"9223372036854775808", "-9223372036854775809"}) {
    json::ParseError error;
    require(!json::parse(token, &error) && !error.message.empty(), "accepted integer overflow");
  }
}

void check_literals() {
  using namespace nebula::frontend;
  for (const auto& [text, expected] :
       {std::pair{"1_23.45e+2", 12345.0}, std::pair{"5e-324", std::numeric_limits<double>::denorm_min()},
        std::pair{"1.2345678901234567", 1.2345678901234567}}) {
    const auto source = std::string("fn sample() -> Float { return ") + text + " }";
    auto program = Parser(Lexer(source, "sample.nb").lex_all()).parse_program();
    const auto& fn = std::get<Function>(program.items.at(0).node);
    const auto& ret = std::get<Stmt::Return>(fn.body.value().stmts.at(0).node);
    require(ret.value && std::get<Expr::FloatLit>(ret.value->node).value == expected,
            "incorrect source Float literal");
  }
}
} // namespace

int main() {
  try {
    check_document();
    check_floats();
    check_literals();
    const auto previous = std::locale::global(std::locale(std::locale::classic(), new GroupedNumbers));
    check_document();
    check_floats();
    check_literals();
    std::locale::global(previous);
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return EXIT_FAILURE;
  }
  return EXIT_SUCCESS;
}
