#include "frontend/format.hpp"
#include "frontend/lexer.hpp"
#include "frontend/parser.hpp"

#include <iostream>
#include <string>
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
      {"fn f() { let cb = async fn() -> Int { return n } }",
       "fn f() { let cb = fn() -> Int { return n } }"},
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
      {"fn f<'a>(ref 'a p: Int) -> ref 'a Int { return p }",
       "fn f<'a>(ref 'a p: Int) -> Int { return p }"},
      {"fn f() { let ref q = p.x }", "fn f() { let q = p.x }"},
      {"fn f<'a>(ref 'a x: Int) -> Fn<'a>() -> Int {}",
       "fn f<'a>(ref 'a x: Int) -> Fn() -> Int {}"},
      {"fn f() { let cb = fn[copy x]() { x += 1 } }",
       "fn f() { let cb = fn[shared x]() { x += 1 } }"},
      {"fn f() { let cb = fn[ref shared x]() { let i = x } }",
       "fn f() { let cb = fn[shared x]() { let i = x } }"},
      {"fn f(cb: Fn(ref Int) -> Void) {}", "fn f(cb: Fn(Int) -> Void) {}"},
      {"fn f() { let cb = fn(ref x: Int) { x = x + delta } }",
       "fn f() { let cb = fn(x: Int) { x = x + delta } }"},
      {"fn f() { return fn(x: Int) -> Int { return x + left } }",
       "fn f() { return fn(x: Int) -> Int { return x + right } }"},
      {"fn f() { let { x: a } = obj }", "fn f() { let { x: _ } = obj }"},
      {"fn f() { return a - (b - c) }", "fn f() { return a - b - c }"},
      {"fn f() { return match x { true => 1, _ => 2 } }",
       "fn f() { return match x { false => 1, _ => 2 } }"},
      {"fn f() { return match x { Some(Ok(y)) if y > 0 => y, _ => 2 } }",
       "fn f() { return match x { Some(Ok(y)) => y, _ => 2 } }"},
      {"fn f() { match x { Item({a}) if ready(a)? && a > 1 => { use(a) } } }",
       "fn f() { match x { Item({a}) if ready(a)? && a > 2 => { use(a) } } }"},
      {"fn f() { return match x { Some(Ok(y)) => y, Some(Err(_)) => 0, None => 1 } }",
       "fn f() { return match x { Some(Err(y)) => y, Some(Err(_)) => 0, None => 1 } }"},
      {"fn f() { match x { Item(Ready({a, b: x})) => { use(x) } } }",
       "fn f() { match x { Item(Ready({a, b: y})) => { use(x) } } }"},
      {"fn f() { return match x { Item(None()) => 0, Item(true) => 1 } }",
       "fn f() { return match x { Item(None) => 0, Item(true) => 1 } }"},
      {"fn f() { (match x { true => a, _ => b }) }",
       "fn f() { (match x { true => a, _ => c }) }"},
      {"@test fn f() {}", "fn f() {}"},
      {"struct S { x: Int }", "struct S { x: Bool }"},
      {"struct S { ref v: Int = self.data.x }", "struct S { ref v: Int = self.data.y }"},
      {"struct S { ref v: Int = self.x }", "struct S { ref shared v: Int = self.x }"},
      {"struct S { ref v: Int = self.x }", "struct S { v: Int }"},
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
  constexpr std::string_view adjacent[] = {
      "let a = source\n1 + 2", "let { a } = source\n1 + 2",
      "a = value.field\n1 * 2", "a.field = !value.field\n1 + 2",
      "(x)\n(match y { true => a, _ => b })", "(x)\n(await next()).value",
      "(target.field)\n(shared value)?", "return (foo)\n(1 + 2)",
      "let a = (await foo)\n(!x).field", "if true { let a = x\n2 + 3 }",
      "let a = x\n1 + 2\nlet b = obj.item\n3 + 4", "target(1 + 2)\n3 + 4",
  };
  for (const auto statements : adjacent) {
    if (!preserves("async fn f() { " + std::string(statements) + " }")) return 1;
  }
  constexpr std::string_view ops[] = {
      "+", "-", "*", "/", "%", "==", "!=", "<", "<=", ">", ">=", "&&", "||",
  };
  for (const auto first : ops) {
    for (const auto second : ops) {
      const auto left = std::string("x ") + std::string(first) + " y";
      const auto right = std::string("y ") + std::string(second) + " z";
      if (!preserves("fn f() { return (" + left + ") " + std::string(second) + " z }") ||
          !preserves("fn f() { return x " + std::string(first) + " (" + right + ") }"))
        return 1;
    }
  }
  std::string long_chain = "fn f() { return x";
  for (int i = 0; i < 384; ++i) long_chain += " + y * 2 - z / 3";
  long_chain += " }";
  if (!preserves(long_chain)) return 1;
  const auto chain = parse(long_chain);
  for (const auto offset : {long_chain.find('x'), long_chain.find('+', long_chain.size() / 2),
                            long_chain.rfind('3')}) {
    auto changed = long_chain;
    changed.at(offset) = changed.at(offset) == '+' ? '-' : '4';
    if (same_program_syntax(chain, parse(changed))) {
      std::cerr << "missed a change in a long expression at " << offset << '\n';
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
