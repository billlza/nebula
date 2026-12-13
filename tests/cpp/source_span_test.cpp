#include "frontend/errors.hpp"
#include "frontend/lexer.hpp"
#include "frontend/parser.hpp"

#include <cstdlib>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

namespace {
using namespace nebula::frontend;

void require(bool ok, const char *message) {
  if (!ok)
    throw std::runtime_error(message);
}

std::vector<Token> detached_tokens(const std::string &path) {
  std::string text = "fn deliberately_long_function_name_for_source_storage() -> Int {\n";
  for (int i = 0; i < 1024; ++i)
    text += "  let value_" + std::to_string(i) + " = 37\n";
  text += "  return 42\n}\n";
  return Lexer(text, path).lex_all();
}

void check_shared_storage() {
  const auto path = std::string(180, 'x') + "/module with spaces/input.nb";
  auto tokens = detached_tokens(path);
  require(tokens.size() > 4096 && tokens.back().kind == TokenKind::Eof,
          "incomplete token sequence");
  const auto anchor = tokens.front().span;
  for (const auto &token : tokens) {
    require(token.span.source_path.str() == path, "detached token lost its path");
    require(token.span.source_path.str().data() == anchor.source_path.str().data(),
            "tokens from one lexer duplicated the input path");
  }

  auto program = Parser(std::move(tokens)).parse_program();
  require(program.items.size() == 1, "unexpected top-level items");
  const auto &fn = std::get<Function>(program.items.front().node);
  require(fn.name == "deliberately_long_function_name_for_source_storage" && fn.body &&
            fn.body->stmts.size() == 1025,
          "detached lexemes changed");
  const auto &last = fn.body->stmts.back().span;
  require(last.start.line == 1026 && last.start.col == 3, "statement positions drifted");
  require(last.source_path.str().data() == anchor.source_path.str().data(),
          "the parser duplicated the input path");

  const SourcePath same_spelling(path);
  const SourcePath other_spelling(path + ".next");
  require(same_spelling == last.source_path && path == last.source_path &&
            last.source_path == path && !(same_spelling < last.source_path) &&
            last.source_path < other_spelling && other_spelling != last.source_path,
          "paths must compare by spelling, independently of allocation");
  auto copy = last;
  copy.set_source_path("other.nb");
  require(last.source_path.str() == path && copy.source_path.str() == "other.nb",
          "rewriting a diagnostic path modified another span");
  copy.set_source_path({});
  require(copy.source_path.empty() && copy.source_path.str().empty(), "failed to clear path");
  const auto anonymous = Lexer("fn").lex_all();
  require(anonymous.front().span.source_path.empty(), "undesired default path");
}

void check_numbers() {
  const auto tokens = Lexer("12_3.4_5e+6_7 2E-8", "numeric.nb").lex_all();
  require(tokens.size() == 3 && tokens[0].kind == TokenKind::FloatLit &&
            tokens[0].lexeme == "123.45e+67" && tokens[1].lexeme == "2E-8",
          "exponent normalization changed");
  for (const char *source : {"1e", "3E+", "5E_1", "1e2_", "2e+9__0"}) {
    try {
      (void)Lexer(source, "numeric.nb").lex_all();
      throw std::runtime_error("malformed exponent was accepted");
    } catch (const LexError &error) {
      require(error.span.source_path.str() == "numeric.nb" && error.span.start.offset == 0,
              "missing numeric diagnostic location");
    }
  }
}

void check_recursion_error() {
  const auto path = std::string(100, 'p') + "/depth.nb";
  const auto text = "fn main() -> Int { return " + std::string(600, '+') + "1 }";
  try {
    (void)Parser(Lexer(text, path).lex_all()).parse_program();
    throw std::runtime_error("missing parser depth error");
  } catch (const ParseError &error) {
    require(std::string_view(error.what()).find("nesting too deep") != std::string_view::npos &&
              error.span.source_path.str() == path && text.at(error.span.start.offset) == '+',
            "depth error lost its token location");
  }
}
} // namespace

int main() {
  try {
    check_shared_storage();
    check_numbers();
    check_recursion_error();
    std::cout << "source-span-storage-ok\n";
    return EXIT_SUCCESS;
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return EXIT_FAILURE;
  }
}
