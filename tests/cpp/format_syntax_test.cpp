#include "frontend/format.hpp"
#include "frontend/lexer.hpp"
#include "frontend/parser.hpp"

#include <iostream>
#include <string_view>
#include <utility>

namespace {

using nebula::frontend::Program;
using nebula::frontend::render_program;
using nebula::frontend::same_program_syntax;

Program parse(std::string_view text) {
  nebula::frontend::Lexer lexer(text, "format.nb");
  return nebula::frontend::Parser(lexer.lex_all()).parse_program();
}

bool preserves(std::string_view text) {
  const auto before = parse(text);
  const auto output = render_program(before, text);
  const auto after = parse(output);
  if (same_program_syntax(before, after) && render_program(after, output) == output) return true;
  std::cerr << "formatter changed syntax or lost idempotence: " << text << '\n';
  return false;
}

} // namespace

int main() {
  constexpr std::pair<std::string_view, std::string_view> changes[] = {
      {"async fn f() {}", "fn f() {}"},
      {"fn f() { return await x }", "fn f() { return x }"},
      {"async fn f() { return (await load())? }", "async fn f() { return await load()? }"},
      {"async fn f() { return (await load()).x }", "async fn f() { return await load().x }"},
      {"async fn f() { (await load()).go() }", "async fn f() { await load().go() }"},
      {"fn f() { return (!x).flag }", "fn f() { return !x.flag }"},
      {"fn f() { return (shared x).flag }", "fn f() { return shared x.flag }"},
      {"fn f() { return 1.0 }", "fn f() { return 1 }"},
      {"fn f() { return 1.2345678901234567 }", "fn f() { return 1.23457 }"},
      {R"(fn f() { return "a\nb" })", R"(fn f() { return "a\\nb" })"},
      {"fn f(ref x: Int) {}", "fn f(x: Int) {}"},
      {"fn f() { let { x: a } = obj }", "fn f() { let { x: _ } = obj }"},
      {"fn f() { return a - (b - c) }", "fn f() { return a - b - c }"},
      {"fn f() { return match x { true => 1, _ => 2 } }",
       "fn f() { return match x { false => 1, _ => 2 } }"},
      {"fn f() { (match x { true => a, _ => b }) }",
       "fn f() { (match x { true => a, _ => c }) }"},
      {"@test fn f() {}", "fn f() {}"},
      {"struct S { x: Int }", "struct S { x: Bool }"},
      {"enum E { A(Int) }", "enum E { B(Int) }"},
      {"ui Main() { view Input(value = 1) }", "ui Main() { view Input(value = 2) }"},
      {"module x\nimport a\nimport b", "module x\nimport b\nimport a"},
  };
  for (const auto &[original, changed] : changes) {
    if (!preserves(original) || !preserves(changed)) return 1;
    if (same_program_syntax(parse(original), parse(changed))) {
      std::cerr << "missed syntax change: " << original << " versus " << changed << '\n';
      return 1;
    }
  }
  if (!same_program_syntax(parse("fn x(){return 1.0}"),
                           parse("// alternate spelling\nfn x() { return 1e0 }"))) {
    std::cerr << "equivalent syntax at different locations compared unequal\n";
    return 1;
  }
  return 0;
}
