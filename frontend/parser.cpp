#include "frontend/parser.hpp"

#include "frontend/binary_operator.hpp"
#include "frontend/parser_values.hpp"
#include "frontend/errors.hpp"

#include <cstdint>
#include <utility>

namespace nebula::frontend {

Parser::Parser(std::vector<Token> tokens) : toks_(std::move(tokens)) {}

const Token& Parser::peek(std::size_t lookahead) const {
  const std::size_t j = i_ + lookahead;
  if (j >= toks_.size()) return toks_.back();
  return toks_[j];
}

bool Parser::eof() const { return at(TokenKind::Eof); }
bool Parser::at(TokenKind k) const { return peek().kind == k; }

const Token& Parser::bump() {
  if (i_ < toks_.size()) return toks_[i_++];
  return toks_.back();
}

bool Parser::match(TokenKind k) {
  if (!at(k)) return false;
  bump();
  return true;
}

const Token& Parser::expect(TokenKind k, const char* what) {
  if (at(k)) return bump();
  const Token& t = peek();
  throw ParseError(std::string("expected ") + what + ", got " + token_kind_name(t.kind), t.span);
}

std::vector<std::string> Parser::parse_annotations() {
  std::vector<std::string> ann;
  while (match(TokenKind::At)) {
    const Token& t = peek();
    if (t.kind == TokenKind::Ident || t.kind == TokenKind::KwUnsafe) {
      ann.push_back(t.lexeme);
      (void)bump();
      continue;
    }
    throw ParseError("expected annotation name", t.span);
  }
  return ann;
}

std::string Parser::parse_module_path(bool allow_package_qualifier) {
  const Token& first = expect(TokenKind::Ident, "module path");
  std::string path = first.lexeme;
  if (allow_package_qualifier && match(TokenKind::ColonColon)) {
    const Token& next = expect(TokenKind::Ident, "dependency package module path");
    path += "::";
    path += next.lexeme;
  }
  while (match(TokenKind::Dot)) {
    const Token& next = expect(TokenKind::Ident, "module path segment");
    path += ".";
    path += next.lexeme;
  }
  return path;
}

Program Parser::parse_module_header() {
  Program p;
  if (match(TokenKind::KwModule)) {
    p.module_name = parse_module_path(false);
  }
  while (match(TokenKind::KwImport)) {
    p.imports.push_back(parse_module_path(true));
  }
  return p;
}

Program Parser::parse_program() {
  Program p = parse_module_header();
  while (!eof()) {
    p.items.push_back(parse_item_with_annotations());
  }
  return p;
}

Item Parser::parse_item_with_annotations() {
  const Token& first = peek();
  auto annotations = parse_annotations();
  const Token& t = peek();
  Item it;
  switch (t.kind) {
  case TokenKind::KwAsync:
    bump();
    it.node = parse_function(std::move(annotations), FunctionForm::Named, true);
    break;
  case TokenKind::KwFn: it.node = parse_function(std::move(annotations)); break;
  case TokenKind::KwExtern: it.node = parse_function(std::move(annotations), FunctionForm::Extern); break;
  case TokenKind::KwStruct: it.node = parse_struct(std::move(annotations)); break;
  case TokenKind::KwEnum: it.node = parse_enum(std::move(annotations)); break;
  case TokenKind::Ident:
    if (t.lexeme == "interface") {
      bump();
      Interface decl;
      decl.annotations = std::move(annotations);
      decl.name = expect(TokenKind::Ident, "interface name").lexeme;
      decl.type_params = parse_type_param_names();
      decl.requirements = parse_interface_members(true);
      decl.span = parser_values::make_span(t.span.start, toks_[i_ - 1].span.end, t.span.source_path);
      it.node = std::move(decl);
      break;
    }
    if (t.lexeme == "impl") {
      bump();
      Implementation impl;
      impl.annotations = std::move(annotations);
      impl.interface_type = parse_type();
      impl.methods = parse_interface_members(false);
      impl.span = parser_values::make_span(t.span.start, toks_[i_ - 1].span.end, t.span.source_path);
      it.node = std::move(impl);
      break;
    }
    if (t.lexeme == "ui") {
      it.node = parse_ui(std::move(annotations));
      break;
    }
    [[fallthrough]];
  default:
    throw ParseError("expected item (fn/extern fn/struct/enum/ui/interface/impl)", t.span);
  }

  // The complete item includes annotations, modifiers and closing delimiters.
  // The child retains its own diagnostic span, starting at its keyword.
  it.span = parser_values::make_span(first.span.start, toks_[i_ - 1].span.end, first.span.source_path);
  return it;
}

UiProp Parser::parse_ui_prop() {
  const Token& name = expect(TokenKind::Ident, "UI property name");
  expect(TokenKind::Equal, "`=`");
  auto value = parse_expr();
  UiProp prop;
  prop.name = name.lexeme;
  prop.span = parser_values::make_span(name.span.start, value->span.end, name.span.source_path);
  prop.value = std::move(value);
  return prop;
}

std::vector<UiNode> Parser::parse_ui_node_list() {
  expect(TokenKind::LBrace, "`{`");
  std::vector<UiNode> nodes;
  while (!at(TokenKind::RBrace) && !eof()) {
    nodes.push_back(parse_ui_node());
  }
  expect(TokenKind::RBrace, "`}`");
  return nodes;
}

UiNode Parser::parse_ui_view_node() {
  const Token& start = expect(TokenKind::Ident, "`view`");
  if (start.lexeme != "view") throw ParseError("expected `view`", start.span);
  const Token& component = expect(TokenKind::Ident, "UI component name");
  expect(TokenKind::LParen, "`(`");
  std::vector<UiProp> props;
  if (!at(TokenKind::RParen)) {
    props.push_back(parse_ui_prop());
    while (match(TokenKind::Comma)) {
      if (at(TokenKind::RParen)) break;
      props.push_back(parse_ui_prop());
    }
  }
  const Token& rp = expect(TokenKind::RParen, "`)`");
  std::vector<UiNode> children;
  SourcePos end = rp.span.end;
  if (at(TokenKind::LBrace)) {
    children = parse_ui_node_list();
    if (!children.empty()) {
      end = children.back().span.end;
    }
  }

  UiNode::View view;
  view.component = component.lexeme;
  view.component_span = component.span;
  view.props = std::move(props);
  view.children = std::move(children);

  return UiNode{parser_values::make_span(start.span.start, end, start.span.source_path), std::move(view)};
}

UiNode Parser::parse_ui_if_node() {
  const Token& start = expect(TokenKind::KwIf, "`if`");
  auto cond = parse_expr();
  auto children = parse_ui_node_list();

  UiNode::If if_node;
  if_node.cond = std::move(cond);
  if_node.then_children = std::move(children);

  return UiNode{
      parser_values::make_span(start.span.start,
                if_node.then_children.empty() ? start.span.end : if_node.then_children.back().span.end,
                start.span.source_path),
      std::move(if_node)};
}

UiNode Parser::parse_ui_for_node() {
  const Token& start = expect(TokenKind::KwFor, "`for`");
  const Token& var = expect(TokenKind::Ident, "UI loop variable");
  expect(TokenKind::KwIn, "`in`");
  auto iterable = parse_expr();
  auto children = parse_ui_node_list();

  UiNode::For for_node;
  for_node.var = var.lexeme;
  for_node.var_span = var.span;
  for_node.iterable = std::move(iterable);
  for_node.body = std::move(children);

  return UiNode{
      parser_values::make_span(start.span.start,
                for_node.body.empty() ? start.span.end : for_node.body.back().span.end,
                start.span.source_path),
      std::move(for_node)};
}

UiNode Parser::parse_ui_node() {
  if (at(TokenKind::Ident) && peek().lexeme == "view") return parse_ui_view_node();
  if (at(TokenKind::KwIf)) return parse_ui_if_node();
  if (at(TokenKind::KwFor)) return parse_ui_for_node();
  throw ParseError("expected UI node (view/if/for)", peek().span);
}

Ui Parser::parse_ui(std::vector<std::string> annotations) {
  const Token& kw = expect(TokenKind::Ident, "`ui`");
  if (kw.lexeme != "ui") throw ParseError("expected `ui`", kw.span);
  const Token& name = expect(TokenKind::Ident, "UI name");
  auto params = parse_parameters(false);
  auto body = parse_ui_node_list();

  Ui ui;
  ui.annotations = std::move(annotations);
  ui.name = name.lexeme;
  ui.params = std::move(params);
  ui.body = std::move(body);
  ui.span = parser_values::make_span(kw.span.start, ui.body.empty() ? name.span.end : ui.body.back().span.end, kw.span.source_path);
  return ui;
}

Pattern Parser::parse_pattern(PatternSite site) {
  RecursionGuard guard(*this);
  const Token& start = peek();
  Pattern pattern;
  pattern.span = start.span;
  if (match(TokenKind::LBrace)) {
    if (at(TokenKind::RBrace)) {
      throw ParseError("struct destructuring requires at least one field", peek().span);
    }
    Pattern::Struct record;
    do {
      record.fields.push_back(parse_struct_binding_field(
          site == PatternSite::Let ? site : PatternSite::Nested));
    } while (match(TokenKind::Comma) && !at(TokenKind::RBrace));
    pattern.span.end = expect(TokenKind::RBrace, "`}`").span.end;
    pattern.node = std::move(record);
  } else if (start.kind == TokenKind::Ident && start.lexeme == "_") {
    (void)bump();
    pattern.node = Pattern::Wildcard{};
  } else if (site != PatternSite::Root && at(TokenKind::Ident) && peek(1).kind != TokenKind::LParen) {
    pattern.node = Pattern::Binding{bump().lexeme};
  } else if (site == PatternSite::Let) {
    throw ParseError("let destructuring requires irrefutable field bindings", start.span);
  } else if (match(TokenKind::KwTrue) || match(TokenKind::KwFalse)) {
    pattern.node = Pattern::BoolLit{start.kind == TokenKind::KwTrue};
  } else {
    const Token& name = expect(TokenKind::Ident, "match pattern");
    Pattern::Variant variant;
    variant.name = name.lexeme;
    variant.name_span = name.span;
    if (match(TokenKind::LParen)) {
      variant.parentheses = true;
      if (!at(TokenKind::RParen)) {
        variant.payload = std::make_unique<Pattern>(parse_pattern(PatternSite::Nested));
      }
      pattern.span.end = expect(TokenKind::RParen, "`)`").span.end;
    }
    pattern.node = std::move(variant);
  }
  return pattern;
}

StructBindingField Parser::parse_struct_binding_field(PatternSite site) {
  const Token& field = expect(TokenKind::Ident, "field name");
  StructBindingField out;
  out.name = field.lexeme;
  out.span = field.span;
  out.value = std::make_unique<Pattern>();
  if (match(TokenKind::Colon)) {
    *out.value = parse_pattern(site);
    out.span.end = out.value->span.end;
  } else {
    out.value->span = field.span;
    out.value->node = Pattern::Binding{field.lexeme};
  }
  return out;
}

Block Parser::parse_block() {
  const Token& lb = expect(TokenKind::LBrace, "`{`");
  Block b;
  b.span = lb.span;
  while (!at(TokenKind::RBrace)) {
    auto ann = parse_annotations();
    b.stmts.push_back(parse_stmt_with_annotations(std::move(ann)));
  }
  const Token& rb = expect(TokenKind::RBrace, "`}`");
  b.span.end = rb.span.end;
  return b;
}

Stmt Parser::parse_stmt() {
  auto ann = parse_annotations();
  return parse_stmt_with_annotations(std::move(ann));
}

Stmt Parser::parse_stmt_with_annotations(std::vector<std::string> annotations) {
  RecursionGuard guard(*this);
  const Token& start = peek();

  Stmt s;
  s.annotations = std::move(annotations);

  if (match(TokenKind::KwLet)) {
    if (at(TokenKind::LBrace)) {
      Stmt::LetStruct n;
      n.pattern = parse_pattern(PatternSite::Let);
      expect(TokenKind::Equal, "`=`");
      n.value = parse_expr();
      s.node = std::move(n);
      s.span = parser_values::make_span(start.span.start, std::get<Stmt::LetStruct>(s.node).value->span.end,
                         start.span.source_path);
      return s;
    }

    const bool by_ref = match(TokenKind::KwRef);
    const Token& name = expect(TokenKind::Ident, "binding name");
    expect(TokenKind::Equal, "`=`");
    ExprPtr value = parse_expr();
    Stmt::Let n;
    n.is_ref = by_ref;
    n.name = name.lexeme;
    n.value = std::move(value);
    s.node = std::move(n);
    s.span = parser_values::make_span(start.span.start, std::get<Stmt::Let>(s.node).value->span.end,
                       start.span.source_path);
    return s;
  }

  if (match(TokenKind::KwReturn)) {
    ExprPtr value = parse_expr();
    Stmt::Return n;
    n.value = std::move(value);
    s.node = std::move(n);
    s.span = parser_values::make_span(start.span.start, std::get<Stmt::Return>(s.node).value->span.end,
                       start.span.source_path);
    return s;
  }

  if (match(TokenKind::KwRegion)) {
    const Token& name = expect(TokenKind::Ident, "region name");
    Block body = parse_block();
    Stmt::Region n;
    n.name = name.lexeme;
    n.body = std::move(body);
    s.node = std::move(n);
    s.span = parser_values::make_span(start.span.start, std::get<Stmt::Region>(s.node).body.span.end,
                       start.span.source_path);
    return s;
  }

  if (match(TokenKind::KwUnsafe)) {
    Block body = parse_block();
    Stmt::Unsafe n;
    n.body = std::move(body);
    s.node = std::move(n);
    s.span = parser_values::make_span(start.span.start, std::get<Stmt::Unsafe>(s.node).body.span.end,
                       start.span.source_path);
    return s;
  }

  if (match(TokenKind::KwIf)) {
    ExprPtr cond = parse_expr();
    Block then_body = parse_block();
    std::optional<Block> else_body;
    if (match(TokenKind::KwElse)) {
      if (at(TokenKind::KwIf)) {
        Block nested;
        nested.stmts.push_back(parse_stmt());
        nested.span = nested.stmts.back().span;
        else_body = std::move(nested);
      } else {
        else_body = parse_block();
      }
    }
    Stmt::If n;
    n.cond = std::move(cond);
    n.then_body = std::move(then_body);
    n.else_body = std::move(else_body);
    const SourcePos end = n.else_body ? n.else_body->span.end : n.then_body.span.end;
    s.node = std::move(n);
    s.span = parser_values::make_span(start.span.start, end, start.span.source_path);
    return s;
  }

  if (match(TokenKind::KwMatch)) {
    ExprPtr subject = parse_expr();
    const Token& lb = expect(TokenKind::LBrace, "`{`");
    std::vector<MatchArm> arms;
    while (!at(TokenKind::RBrace)) {
      MatchArm arm;
      arm.pattern = parse_pattern();
      if (match(TokenKind::KwIf)) arm.guard = parse_expr();
      expect(TokenKind::FatArrow, "`=>`");
      arm.body = parse_block();
      arm.span = parser_values::make_span(arm.pattern.span.start, arm.body.span.end, arm.pattern.span.source_path);
      arms.push_back(std::move(arm));
      (void)match(TokenKind::Comma);
    }
    const Token& rb = expect(TokenKind::RBrace, "`}`");
    if (arms.empty()) {
      throw ParseError("match requires at least one arm", lb.span);
    }

    Stmt::Match n;
    n.subject = std::move(subject);
    n.arms = std::move(arms);
    s.node = std::move(n);
    s.span = parser_values::make_span(start.span.start, rb.span.end, start.span.source_path);
    return s;
  }

  if (match(TokenKind::KwFor)) {
    const Token& var = expect(TokenKind::Ident, "loop variable");
    expect(TokenKind::KwIn, "`in`");
    ExprPtr a = parse_expr();
    const bool inclusive_range = match(TokenKind::DotDotDot);
    if (!inclusive_range && !match(TokenKind::DotDot) && !match(TokenKind::DotDotLess)) {
      const Token& t = peek();
      throw ParseError("expected range operator (`..`, `..<`, or `...`)", t.span);
    }
    ExprPtr b = parse_expr();
    Block body = parse_block();
    Stmt::For n;
    n.var = var.lexeme;
    n.start = std::move(a);
    n.end = inclusive_range ? parser_values::make_inclusive_range_end(std::move(b)) : std::move(b);
    n.body = std::move(body);
    s.node = std::move(n);
    s.span = parser_values::make_span(start.span.start, std::get<Stmt::For>(s.node).body.span.end,
                       start.span.source_path);
    return s;
  }

  if (match(TokenKind::KwWhile)) {
    ExprPtr cond = parse_expr();
    Block body = parse_block();
    Stmt::While n;
    n.cond = std::move(cond);
    n.body = std::move(body);
    s.node = std::move(n);
    s.span = parser_values::make_span(start.span.start, std::get<Stmt::While>(s.node).body.span.end,
                       start.span.source_path);
    return s;
  }

  if (match(TokenKind::KwBreak)) {
    s.node = Stmt::Break{};
    s.span = start.span;
    return s;
  }

  if (match(TokenKind::KwContinue)) {
    s.node = Stmt::Continue{};
    s.span = start.span;
    return s;
  }

  // Rooted assignment statement forms:
  //   Ident ('=' | op=) Expr
  //   Ident ('.' Ident)+ ('=' | op=) Expr
  if (at(TokenKind::Ident)) {
    std::size_t lookahead = 1;
    while (peek(lookahead).kind == TokenKind::Dot && peek(lookahead + 1).kind == TokenKind::Ident) {
      lookahead += 2;
    }

    const TokenKind tail = peek(lookahead).kind;
    const auto compound = parser_values::compound_to_binop(tail);
    if (tail == TokenKind::Equal || compound) {
      const Token& base = bump();
      auto lhs = compound ? parser_values::make_var_name_expr(base) : nullptr;
      std::string path;
      for (std::size_t i = 1; i < lookahead; i += 2) {
        expect(TokenKind::Dot, "field separator");
        const Token& member = expect(TokenKind::Ident, "field name");
        if (!path.empty()) path.push_back('.');
        path += member.lexeme;
        if (compound) lhs = parser_values::make_field_expr(std::move(lhs), member);
      }
      expect(tail, "assignment operator");

      auto value = parse_expr();
      if (compound) value = parser_values::make_binary_expr(*compound, std::move(lhs), std::move(value));
      s.span = parser_values::make_span(start.span.start, value->span.end, start.span.source_path);
      if (path.empty()) {
        s.node = Stmt::AssignVar{base.lexeme, std::move(value)};
      } else {
        s.node = Stmt::AssignField{base.lexeme, std::move(path), std::move(value), compound.has_value()};
      }
      return s;
    }
  }

  // Expr statement
  ExprPtr e = parse_expr();
  if (at(TokenKind::Equal) || parser_values::compound_to_binop(peek().kind)) {
    throw ParseError(
        "assignment target must be a rooted name or rooted field chain; temporary-base assignment is not supported",
        peek().span);
  }
  Stmt::ExprStmt n;
  n.expr = std::move(e);
  s.node = std::move(n);
  s.span = parser_values::make_span(start.span.start, std::get<Stmt::ExprStmt>(s.node).expr->span.end,
                     start.span.source_path);
  return s;
}

Parser::RecursionGuard::RecursionGuard(Parser& parser) : parser_(parser) {
  if (parser_.depth_ >= Parser::kMaxRecursionDepth) {
    throw ParseError("nesting too deep; exceeds " +
                         std::to_string(Parser::kMaxRecursionDepth) + " levels",
                     parser_.peek().span);
  }
  ++parser_.depth_;
}

Parser::RecursionGuard::~RecursionGuard() { --parser_.depth_; }

ExprPtr Parser::parse_expr(int min_prec) {
  RecursionGuard guard(*this);
  ExprPtr lhs = parse_prefix();

  while (const auto op = parser_values::binop(peek().kind)) {
    const int prec = binary_syntax(*op).precedence;
    if (prec < min_prec) break;

    bump();
    ExprPtr rhs = parse_expr(prec + 1); // left associative

    lhs = parser_values::make_binary_expr(*op, std::move(lhs), std::move(rhs));
  }

  return lhs;
}

ExprPtr Parser::parse_prefix() {
  RecursionGuard guard(*this);
  const Token& t = peek();

  auto mk_prefix = [&](Expr::PrefixKind k) -> ExprPtr {
    const Token& kw = bump();
    ExprPtr inner = parse_prefix();
    auto e = std::make_unique<Expr>();
    Expr::Prefix p;
    p.kind = k;
    p.inner = std::move(inner);
    e->span = parser_values::make_span(kw.span.start, p.inner->span.end, kw.span.source_path);
    e->node = std::move(p);
    return e;
  };

  if (match(TokenKind::Plus)) {
    return parse_prefix();
  }
  if (match(TokenKind::Minus)) {
    ExprPtr rhs = parse_prefix();
    return parser_values::make_binary_expr(Expr::BinOp::Sub, parser_values::make_int_lit_expr(0, t.span), std::move(rhs));
  }
  if (match(TokenKind::Bang)) {
    ExprPtr rhs = parse_prefix();
    auto out = std::make_unique<Expr>();
    Expr::Unary unary;
    unary.op = Expr::UnaryOp::Not;
    unary.inner = std::move(rhs);
    out->span = parser_values::make_span(t.span.start, unary.inner->span.end, t.span.source_path);
    out->node = std::move(unary);
    return out;
  }

  switch (t.kind) {
  case TokenKind::KwAwait: {
    const Token& kw = bump();
    ExprPtr inner = parse_prefix();
    auto e = std::make_unique<Expr>();
    Expr::Await a;
    a.inner = std::move(inner);
    e->span = parser_values::make_span(kw.span.start, a.inner->span.end, kw.span.source_path);
    e->node = std::move(a);
    return e;
  }
  case TokenKind::KwShared: return mk_prefix(Expr::PrefixKind::Shared);
  case TokenKind::KwUnique: return mk_prefix(Expr::PrefixKind::Unique);
  case TokenKind::KwHeap: return mk_prefix(Expr::PrefixKind::Heap);
  case TokenKind::KwPromote: return mk_prefix(Expr::PrefixKind::Promote);
  default: return parse_primary();
  }
}

// A qualified requirement uses only bare type parameters. Looking for the
// whole '<T, U>.' prefix leaves comparisons and ordinary method calls alone.
bool Parser::starts_requirement_call() const {
  if (peek(1).kind != TokenKind::Less) return false;
  std::size_t i = 2;
  while (peek(i).kind == TokenKind::Ident) {
    ++i;
    if (peek(i).kind == TokenKind::Greater) return peek(i + 1).kind == TokenKind::Dot;
    if (peek(i).kind != TokenKind::Comma) return false;
    ++i;
  }
  return false;
}

ExprPtr Parser::parse_primary() {
  const Token& t = peek();
  auto parse_call_args = [&]() {
    std::vector<ExprPtr> args;
    while (!at(TokenKind::RParen)) {
      args.push_back(parse_expr());
      if (!match(TokenKind::Comma)) break;
    }
    return args;
  };

  ExprPtr base;
  if (at(TokenKind::KwFn) || at(TokenKind::KwAsync)) {
    const bool async = match(TokenKind::KwAsync);
    auto fn = std::make_unique<Function>(parse_function({}, FunctionForm::Closure, async));
    fn->span.start = t.span.start;
    base = std::make_unique<Expr>();
    base->span = fn->span;
    base->node = Expr::Closure{std::move(fn)};
  } else if (match(TokenKind::KwMatch)) {
    ExprPtr subject = parse_expr();
    const Token& lb = expect(TokenKind::LBrace, "`{`");
    std::vector<MatchExprArmPtr> arms;
    while (!at(TokenKind::RBrace)) {
      auto arm = std::make_unique<MatchExprArm>();
      arm->pattern = parse_pattern();
      if (match(TokenKind::KwIf)) arm->guard = parse_expr();
      expect(TokenKind::FatArrow, "`=>`");
      arm->value = parse_expr();
      arm->span =
          parser_values::make_span(arm->pattern.span.start, arm->value->span.end, arm->pattern.span.source_path);
      arms.push_back(std::move(arm));
      (void)match(TokenKind::Comma);
    }
    const Token& rb = expect(TokenKind::RBrace, "`}`");
    if (arms.empty()) {
      throw ParseError("match requires at least one arm", lb.span);
    }
    auto e = std::make_unique<Expr>();
    Expr::Match m;
    m.subject = std::move(subject);
    m.arms = std::move(arms);
    e->span = parser_values::make_span(t.span.start, rb.span.end, t.span.source_path);
    e->node = std::move(m);
    base = std::move(e);
  } else if (match(TokenKind::IntLit)) {
    auto e = std::make_unique<Expr>();
    Expr::IntLit n;
    n.value = parser_values::parse_int_literal(t);
    e->span = t.span;
    e->node = n;
    base = std::move(e);
  } else if (match(TokenKind::FloatLit)) {
    auto e = std::make_unique<Expr>();
    Expr::FloatLit n;
    n.value = parser_values::parse_float_literal(t);
    e->span = t.span;
    e->node = n;
    base = std::move(e);
  } else if (match(TokenKind::KwTrue) || match(TokenKind::KwFalse)) {
    auto e = std::make_unique<Expr>();
    Expr::BoolLit n;
    n.value = (t.kind == TokenKind::KwTrue);
    e->span = t.span;
    e->node = n;
    base = std::move(e);
  } else if (match(TokenKind::StringLit)) {
    auto e = std::make_unique<Expr>();
    Expr::StringLit n;
    n.value = t.lexeme;
    e->span = t.span;
    e->node = std::move(n);
    base = std::move(e);
  } else if (match(TokenKind::LParen)) {
    base = parse_expr();
    expect(TokenKind::RParen, "`)`");
  } else if (at(TokenKind::Ident)) {
    std::optional<Type> interface_type;
    if (starts_requirement_call()) {
      interface_type = parse_type();
      expect(TokenKind::Dot, "`.`");
    }
    const Token& ident = expect(TokenKind::Ident, "function or requirement name");

    if (interface_type || at(TokenKind::LParen)) {
      expect(TokenKind::LParen, "`(`");
      std::vector<ExprPtr> args = parse_call_args();
      const Token& rp = expect(TokenKind::RParen, "`)`");
      auto e = std::make_unique<Expr>();
      Expr::Call c;
      c.callee = ident.lexeme;
      c.callee_span = ident.span;
      c.args = std::move(args);
      c.interface_type = std::move(interface_type);
      e->span = parser_values::make_span(t.span.start, rp.span.end, t.span.source_path);
      e->node = std::move(c);
      base = std::move(e);
    } else {
      base = parser_values::make_var_name_expr(ident);
    }
  } else {
    throw ParseError("expected expression", t.span);
  }

  while (true) {
    if (match(TokenKind::Dot)) {
      const Token& member = expect(TokenKind::Ident, "member name");
      if (match(TokenKind::LParen)) {
        std::vector<ExprPtr> args = parse_call_args();
        const Token& rp = expect(TokenKind::RParen, "`)`");
        auto e = std::make_unique<Expr>();
        Expr::MethodCall c;
        c.base = std::move(base);
        c.method = member.lexeme;
        c.method_span = member.span;
        c.args = std::move(args);
        e->span = parser_values::make_span(c.base->span.start, rp.span.end, c.base->span.source_path);
        e->node = std::move(c);
        base = std::move(e);
      } else {
        base = parser_values::make_field_expr(std::move(base), member);
      }
      continue;
    }
    if (match(TokenKind::Question)) {
      const Token& q = toks_[i_ - 1];
      auto e = std::make_unique<Expr>();
      Expr::Try tr;
      tr.inner = std::move(base);
      e->span = parser_values::make_span(tr.inner->span.start, q.span.end, tr.inner->span.source_path);
      e->node = std::move(tr);
      base = std::move(e);
      continue;
    }
    break;
  }

  return base;
}

} // namespace nebula::frontend
