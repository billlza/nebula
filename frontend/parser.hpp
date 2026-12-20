#pragma once

#include "frontend/ast.hpp"
#include "frontend/token.hpp"

#include <optional>
#include <utility>
#include <vector>

namespace nebula::frontend {

class Parser {
public:
  explicit Parser(std::vector<Token> tokens);

  Program parse_program();
  Program parse_module_header();

  // Parsing only advances the cursor. A formatter can reuse the original
  // tokens for comment alignment once it has finished using this parser.
  [[nodiscard]] std::vector<Token> take_tokens() && { return std::move(toks_); }

private:
  std::vector<Token> toks_;
  std::size_t i_ = 0;

  // Bounds recursive-descent nesting (parenthesized/unary expressions and
  // nested blocks) so a pathologically deep input yields a diagnostic instead
  // of exhausting the C++ stack and crashing. The limit is far beyond any
  // hand-written or realistically generated source.
  // Sized for the worst-case path (statement/block nesting, whose frames are
  // large): 512 levels stays comfortably within an 8MB — or even a 4MB — stack
  // while exceeding any realistic source by an order of magnitude (clang's
  // default bracket depth is 256).
  std::size_t depth_ = 0;
  static constexpr std::size_t kMaxRecursionDepth = 512;

  class RecursionGuard {
  public:
    explicit RecursionGuard(Parser& parser);
    ~RecursionGuard();
    RecursionGuard(const RecursionGuard&) = delete;
    RecursionGuard& operator=(const RecursionGuard&) = delete;

  private:
    Parser& parser_;
  };

  const Token& peek(std::size_t lookahead = 0) const;
  bool eof() const;
  bool at(TokenKind k) const;
  const Token& bump();
  bool match(TokenKind k);
  const Token& expect(TokenKind k, const char* what);

  std::vector<std::string> parse_annotations();
  std::string parse_module_path(bool allow_package_qualifier = false);
  Item parse_item_with_annotations();
  enum class FunctionForm { Named, Extern, Requirement, Closure };
  Function parse_function(std::vector<std::string> annotations,
                          FunctionForm form = FunctionForm::Named, bool is_async = false);
  std::vector<Function> parse_interface_members(bool requirements);
  bool starts_requirement_call() const;
  Struct parse_struct(std::vector<std::string> annotations);
  Enum parse_enum(std::vector<std::string> annotations);
  Ui parse_ui(std::vector<std::string> annotations);
  std::vector<UiNode> parse_ui_node_list();
  UiNode parse_ui_node();
  UiNode parse_ui_view_node();
  UiNode parse_ui_if_node();
  UiNode parse_ui_for_node();
  UiProp parse_ui_prop();

  std::vector<Param> parse_parameters(bool allow_lifetimes);
  std::vector<std::string> parse_type_param_names(std::vector<std::string>* lifetimes = nullptr);
  std::string parse_lifetime();
  Type parse_type();
  enum class PatternSite { Root, Nested, Let };
  Pattern parse_pattern(PatternSite site = PatternSite::Root);
  StructBindingField parse_struct_binding_field(PatternSite site);

  Block parse_block();
  Stmt parse_stmt();
  Stmt parse_stmt_with_annotations(std::vector<std::string> annotations);

  // Expressions
  ExprPtr parse_expr(int min_prec = 0);
  ExprPtr parse_prefix();
  ExprPtr parse_primary();

};

} // namespace nebula::frontend
