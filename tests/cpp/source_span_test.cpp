#include "cli/project_sources.hpp"
#include "frontend/errors.hpp"
#include "frontend/lexer.hpp"
#include "frontend/parser.hpp"

#include <cstdlib>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <type_traits>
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

void check_qualified_names() {
  require(QualifiedName{"", "", "entry"}.display_name() == "entry", "unqualified name changed");
  require(QualifiedName{"pkg", "", "entry"}.display_name() == "pkg::entry", "package separator");
  require(QualifiedName{"", "mod", "entry"}.display_name() == "mod::entry", "module separator");
  require(QualifiedName{"pkg", "mod", ""}.display_name() == "pkg::mod::", "empty local name");
  const std::string package(120, 'p');
  const std::string module(144, 'm');
  const std::string local("name\0suffix", 11);
  const QualifiedName name{package, module, local};
  require(name.display_name() == package + "::" + module + "::" + local,
          "qualified name lost a component or an embedded byte");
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

void check_type_and_block_spans() {
  const std::string text = "fn render(x: Fn(Box<Int>) -> String) -> Result<Int, String> {\n"
                           "  if true { } else if false { }\n"
                           "}";
  const auto tree = Parser(Lexer(text, "types.nb").lex_all()).parse_program();
  const auto &fn = std::get<Function>(tree.items.at(0).node);
  const auto &callback = fn.params.at(0).type;
  const auto &branch = std::get<Stmt::If>(fn.body.value().stmts.at(0).node);
  const auto check = [&](const Span &span, std::string_view expected) {
    require(span.source_path == "types.nb" &&
              span.source_path.str().data() == fn.span.source_path.str().data(),
            "type or block lost its source file");
    require(span.start.offset <= span.end.offset && span.end.offset <= text.size() &&
              std::string_view(text).substr(span.start.offset,
                                            span.end.offset - span.start.offset) == expected,
            "type or block range changed");
  };
  check(callback.span, "Fn(Box<Int>) -> String");
  check(callback.callable_params.at(0).span, "Box<Int>");
  check(callback.callable_params.at(0).args.at(0).span, "Int");
  require(callback.callable_ret != nullptr, "function type has no return type");
  check(callback.callable_ret->span, "String");
  check(fn.return_type.value().span, "Result<Int, String>");
  check(fn.body.value().span, "{\n  if true { } else if false { }\n}");
  check(branch.then_body.span, "{ }");
  check(branch.else_body.value().span, "if false { }");
}

void check_guard_spans() {
  const std::string text = "fn inspect(v: Bool) { match v { true if v => {} } "
                           "return match v { _ if !v => 0, _ => 1 } }";
  const auto tree = Parser(Lexer(text, "guards.nb").lex_all()).parse_program();
  const auto &stmts = std::get<Function>(tree.items.at(0).node).body.value().stmts;
  const auto &statement = std::get<Stmt::Match>(stmts[0].node).arms[0];
  const auto &arms = std::get<Expr::Match>(std::get<Stmt::Return>(stmts[1].node).value->node).arms;
  const auto check = [&](const Span &span, std::string_view expected) {
    require(span.source_path == "guards.nb" &&
                std::string_view(text).substr(span.start.offset,
                                              span.end.offset - span.start.offset) == expected,
            "guard or arm range included a neighboring token");
  };
  require(statement.guard && arms[0]->guard && !arms[1]->guard, "guard attached to wrong arm");
  check(statement.guard->span, "v");
  check(statement.span, "true if v => {}");
  check(arms[0]->guard->span, "!v");
  check(arms[0]->span, "_ if !v => 0");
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

void check_assignment_spans() {
  constexpr std::pair<std::string_view, Expr::BinOp> operators[] = {
      {"+=", Expr::BinOp::Add}, {"-=", Expr::BinOp::Sub}, {"*=", Expr::BinOp::Mul},
      {"/=", Expr::BinOp::Div}, {"%=", Expr::BinOp::Mod},
  };
  for (const auto &[symbol, op] : operators) {
    const auto text = "fn f() {\n  root . branch\n    .leaf " + std::string(symbol) +
                      " bump()\n  count " + std::string(symbol) +
                      " 1\n  root.branch.leaf = count\n  count = root.branch.leaf\n"
                      "  root.branch.go()\n}";
    const auto tree = Parser(Lexer(text, "fields.nb").lex_all()).parse_program();
    const auto &stmts = std::get<Function>(tree.items.at(0).node).body.value().stmts;
    require(stmts.size() == 5, "assignment parsing consumed another statement");
    const auto &assignment = std::get<Stmt::AssignField>(stmts[0].node);
    const auto &value = std::get<Expr::Binary>(assignment.value->node);
    const auto &leaf = std::get<Expr::Field>(value.lhs->node);
    const auto &branch = std::get<Expr::Field>(leaf.base->node);
    const auto slice = [&](const Span &span) {
      require(span.source_path == "fields.nb" && span.start.offset <= span.end.offset &&
                  span.end.offset <= text.size(),
              "field location escaped the source");
      return std::string_view(text).substr(span.start.offset, span.end.offset - span.start.offset);
    };
    require(assignment.compound && assignment.base == "root" &&
                assignment.field == "branch.leaf" && value.op == op &&
                std::get<Expr::Call>(value.rhs->node).callee == "bump" &&
                slice(value.rhs->span) == "bump()" && slice(stmts[0].span) == slice(assignment.value->span),
            "field assignment changed its operands");
    require(slice(value.lhs->span) == "root . branch\n    .leaf" &&
                slice(leaf.base->span) == "root . branch" && slice(branch.base->span) == "root",
            "intermediate field location extends to another member");
    require(slice(branch.field_span) == "branch" && slice(leaf.field_span) == "leaf" &&
                leaf.field_span.start.line == 3 && leaf.field_span.start.col == 6,
            "compound assignment lost the member token location");
    const auto &variable = std::get<Expr::Binary>(std::get<Stmt::AssignVar>(stmts[1].node).value->node);
    require(variable.op == op && slice(variable.lhs->span) == "count" &&
                std::get<Expr::IntLit>(variable.rhs->node).value == 1,
            "variable assignment changed its operator or operands");
    const auto &plain = std::get<Stmt::AssignField>(stmts[2].node);
    const auto &read = std::get<Expr::Field>(std::get<Stmt::AssignVar>(stmts[3].node).value->node);
    const auto &call = std::get<Expr::MethodCall>(std::get<Stmt::ExprStmt>(stmts[4].node).expr->node);
    require(!plain.compound && plain.field == "branch.leaf" && slice(plain.value->span) == "count" &&
                slice(read.field_span) == "leaf" && call.method == "go" &&
                slice(std::get<Expr::Field>(call.base->node).field_span) == "branch",
            "plain assignments or method calls lost their member locations");
  }
}

void check_project_source_lifetime() {
  std::vector<SourceFile> files;
  std::vector<Program> syntax;
  for (int i = 0; i < 32; ++i) {
    const auto name = "module" + std::to_string(i);
    const auto path = "src/" + name + ".nb";
    const auto text = "module " + name + "\nfn value() -> Int { return 3 }\n";
    files.push_back({path, text, "example", name, {}});
    syntax.push_back(Parser(Lexer(text, path).lex_all()).parse_program());
  }
  const auto *original = syntax.data();
  ProjectSources graph(std::move(files), std::move(syntax));
  static_assert(std::is_same_v<decltype(graph.files()), const std::vector<SourceFile> &>);
  auto parsed = graph.take_programs();
  require(parsed.data() == original && parsed.size() == 32, "project syntax was not transferred");
  require(graph.take_programs().empty(), "project syntax was transferred twice");
  require(graph.files().size() == parsed.size(), "source graph changed during transfer");
  for (std::size_t i = 0; i < parsed.size(); ++i) {
    const auto &file = graph.files()[i];
    const auto &item = parsed[i].items.at(0);
    const auto &fn = std::get<Function>(item.node);
    require(parsed[i].module_name == file.module_name && fn.body &&
              fn.body->span.source_path.str() == file.path,
            "program and file order diverged");
  }
  try {
    ProjectSources incomplete({graph.files().front()}, {});
  } catch (const std::logic_error &) {
    return;
  }
  throw std::runtime_error("a missing project parse was accepted");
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
  std::string nested = "fn inspect() { return match x { ";
  for (int i = 0; i < 600; ++i) nested += "Item(";
  nested += "_" + std::string(600, ')') + " => 1 } }";
  try {
    (void)Parser(Lexer(nested, path).lex_all()).parse_program();
    throw std::runtime_error("missing nested pattern depth error");
  } catch (const ParseError &error) {
    require(std::string_view(error.what()).find("nesting too deep") != std::string_view::npos &&
              error.span.source_path.str() == path && nested.at(error.span.start.offset) == 'I',
            "nested pattern depth error lost its token location");
  }
}
} // namespace

int main() {
  try {
    check_qualified_names();
    check_shared_storage();
    check_type_and_block_spans();
    check_guard_spans();
    check_numbers();
    check_assignment_spans();
    check_project_source_lifetime();
    check_recursion_error();
    std::cout << "source-span-storage-ok\n";
    return EXIT_SUCCESS;
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return EXIT_FAILURE;
  }
}
