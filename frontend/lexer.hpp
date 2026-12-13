#pragma once

#include "frontend/source.hpp"
#include "frontend/token.hpp"

#include <string_view>
#include <vector>

namespace nebula::frontend {

struct CommentSpan {
  SourcePos start;
  SourcePos end;
  std::size_t following_token; // index of the next token, including EOF
};

class Lexer {
public:
  explicit Lexer(std::string_view input, std::string source_path = {});

  // Formatting needs the skipped spans. Other clients only collect tokens.
  std::vector<Token> lex_all(std::vector<CommentSpan>* comments = nullptr);
  // For editor import resolution, include the first token outside the header.
  std::vector<Token> lex_module_header();

private:
  std::string_view input_;
  SourcePath source_path_;
  std::size_t i_ = 0;
  SourcePos pos_{};

  bool eof() const { return i_ >= input_.size(); }
  char peek(std::size_t lookahead = 0) const;
  bool match(char c);
  char bump();

  void skip_ws_and_comments(std::vector<CommentSpan>* comments, std::size_t following_token);

  Token lex_token();
  Token lex_ident_or_keyword();
  Token lex_number();
  Token lex_string();
  Token lex_punct();

  Span span_from(const SourcePos& start) const;
};

} // namespace nebula::frontend

