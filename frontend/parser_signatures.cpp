#include "frontend/parser.hpp"

#include "frontend/errors.hpp"
#include "frontend/parser_values.hpp"

#include <memory>
#include <utility>

namespace nebula::frontend {

std::vector<Function> Parser::parse_interface_members(bool requirements) {
  expect(TokenKind::LBrace, "`{`");
  std::vector<Function> members;
  while (!at(TokenKind::RBrace)) {
    auto annotations = parse_annotations();
    const bool is_async = match(TokenKind::KwAsync);
    const auto form = requirements ? FunctionForm::Requirement : FunctionForm::Named;
    members.push_back(parse_function(std::move(annotations), form, is_async));
  }
  bump();
  return members;
}

Function Parser::parse_function(std::vector<std::string> annotations, FunctionForm form,
                                bool is_async) {
  const bool is_extern = form == FunctionForm::Extern;
  const bool anonymous = form == FunctionForm::Closure;
  const Token& kw = is_extern ? expect(TokenKind::KwExtern, "`extern`") : expect(TokenKind::KwFn, "`fn`");
  if (is_extern) expect(TokenKind::KwFn, "`fn`");
  Function fn;
  if (!anonymous) {
    fn.name = expect(TokenKind::Ident, "function name").lexeme;
    fn.type_params = parse_type_param_names(&fn.lifetimes);
  } else if (match(TokenKind::LBracket)) {
    do {
      CaptureMode mode;
      if (match(TokenKind::KwRef)) {
        mode = match(TokenKind::KwShared) ? CaptureMode::Shared : CaptureMode::Exclusive;
      } else if (match(TokenKind::KwShared)) {
        mode = CaptureMode::SharedState;
      } else if (at(TokenKind::Ident) && peek().lexeme == "copy") {
        bump();
        mode = CaptureMode::Copy;
      } else {
        throw ParseError("expected ref, shared or copy capture", peek().span);
      }
      const auto& binding = expect(TokenKind::Ident, "captured binding");
      fn.capture_specs.push_back({binding.span, binding.lexeme, mode});
    } while (match(TokenKind::Comma));
    expect(TokenKind::RBracket, "closing capture bracket");
  }

  auto params = parse_parameters(true);
  std::optional<Type> ret;
  if (match(TokenKind::Arrow)) {
    fn.returns_ref = match(TokenKind::KwRef);
    fn.returns_shared = fn.returns_ref && match(TokenKind::KwShared);
    if (fn.returns_ref) fn.result_lifetime = parse_lifetime();
    ret = parse_type();
  }

  fn.annotations = std::move(annotations);
  fn.params = std::move(params);
  fn.return_type = std::move(ret);
  fn.is_async = is_async;
  fn.is_extern = is_extern;
  if (!anonymous && at(TokenKind::Ident) && peek().lexeme == "where") {
    bump();
    do {
      if (at(TokenKind::Apostrophe)) {
        const auto start = peek().span;
        auto longer = parse_lifetime();
        expect(TokenKind::Colon, "outlives relation");
        if (!at(TokenKind::Apostrophe)) throw ParseError("expected lifetime after colon", peek().span);
        auto shorter = parse_lifetime();
        auto span = parser_values::make_span(start.start, toks_[i_ - 1].span.end, start.source_path);
        fn.outlives.push_back({span, std::move(longer), std::move(shorter)});
        continue;
      }
      const auto& parameter = expect(TokenKind::Ident, "constrained type parameter");
      expect(TokenKind::Colon, "`:`");
      auto type = parse_type();
      const auto span = parser_values::make_span(parameter.span.start, type.span.end, parameter.span.source_path);
      fn.constraints.push_back(Constraint{span, parameter.lexeme, std::move(type)});
    } while (match(TokenKind::Comma));
  }
  if (is_extern || (form == FunctionForm::Requirement && !at(TokenKind::LBrace))) {
    const auto end = toks_[i_ - 1].span.end;
    fn.span = parser_values::make_span(kw.span.start, end, kw.span.source_path);
  } else {
    fn.body = parse_block();
    fn.span = parser_values::make_span(kw.span.start, fn.body->span.end, kw.span.source_path);
  }
  return fn;
}

std::string Parser::parse_lifetime() {
  if (!match(TokenKind::Apostrophe)) return {};
  return expect(TokenKind::Ident, "lifetime name").lexeme;
}

std::vector<std::string> Parser::parse_type_param_names(std::vector<std::string>* lifetimes) {
  std::vector<std::string> out;
  if (!match(TokenKind::Less)) return out;
  do {
    if (lifetimes && out.empty() && at(TokenKind::Apostrophe))
      lifetimes->push_back(parse_lifetime());
    else
      out.push_back(expect(TokenKind::Ident, "type parameter").lexeme);
  } while (match(TokenKind::Comma));
  expect(TokenKind::Greater, "expected closing angle bracket");
  return out;
}

std::vector<Param> Parser::parse_parameters(bool allow_lifetimes) {
  expect(TokenKind::LParen, "left parenthesis");
  std::vector<Param> params;
  while (!at(TokenKind::RParen)) {
    const auto& start = peek();
    Param p;
    p.is_ref = match(TokenKind::KwRef);
    p.shared = p.is_ref && allow_lifetimes && match(TokenKind::KwShared);
    if (p.is_ref && allow_lifetimes) p.lifetime = parse_lifetime();
    p.name = expect(TokenKind::Ident, "param name").lexeme;
    expect(TokenKind::Colon, "colon");
    p.type = parse_type();
    p.span = parser_values::make_span(start.span.start, p.type.span.end, start.span.source_path);
    params.push_back(std::move(p));
    if (!match(TokenKind::Comma)) break;
  }
  expect(TokenKind::RParen, "right parenthesis");
  return params;
}

Type Parser::parse_type() {
  RecursionGuard guard(*this);
  const Token& name = expect(TokenKind::Ident, "type name");
  Type t;
  t.name = name.lexeme;
  t.span = name.span;

  if (t.name == "Fn" && at(TokenKind::Less) && peek(1).kind == TokenKind::Apostrophe) {
    bump();
    do {
      if (!at(TokenKind::Apostrophe)) throw ParseError("expected a capture lifetime", peek().span);
      t.lifetimes.push_back(parse_lifetime());
    } while (match(TokenKind::Comma));
    const auto& end = expect(TokenKind::Greater, "closing lifetime bracket");
    t.span.end = end.span.end;
    if (!at(TokenKind::LParen)) return t;
  }
  if ((t.name == "Fn" || t.name == "UnsafeFn") && at(TokenKind::LParen)) {
    t.is_unsafe_callable = (t.name == "UnsafeFn");
    expect(TokenKind::LParen, "`(`");
    while (!at(TokenKind::RParen)) {
      t.callable_params_ref.push_back(match(TokenKind::KwRef));
      t.callable_params.push_back(parse_type());
      if (!match(TokenKind::Comma)) break;
    }
    expect(TokenKind::RParen, "`)`");
    expect(TokenKind::Arrow, "`->`");
    t.callable_ret = std::make_unique<Type>(parse_type());
    t.span.end = t.callable_ret->span.end;
    return t;
  }

  if (match(TokenKind::Less)) {
    do {
      if (t.args.empty() && at(TokenKind::Apostrophe))
        t.lifetimes.push_back(parse_lifetime());
      else
        t.args.push_back(parse_type());
    } while (match(TokenKind::Comma));
    const Token& gt = expect(TokenKind::Greater, "`>`");
    t.span.end = gt.span.end;
  }
  return t;
}

Struct Parser::parse_struct(std::vector<std::string> annotations) {
  const Token& kw = expect(TokenKind::KwStruct, "`struct`");
  const Token& name = expect(TokenKind::Ident, "struct name");
  Struct st;
  st.type_params = parse_type_param_names(&st.lifetimes);
  expect(TokenKind::LBrace, "`{`");

  std::vector<Field> fields;
  while (!at(TokenKind::RBrace)) {
    Field f;
    const auto& start = peek().span;
    const bool by_ref = match(TokenKind::KwRef);
    if (by_ref) {
      f.shared = match(TokenKind::KwShared);
      f.lifetime = parse_lifetime();
    }
    const Token& fstart = expect(TokenKind::Ident, "field name");
    expect(TokenKind::Colon, "`:`");
    f.name = fstart.lexeme;
    f.type = parse_type();
    f.span = parser_values::make_span(start.start, f.type.span.end, start.source_path);
    if (by_ref && f.lifetime.empty()) {
      if (!match(TokenKind::Equal))
        throw ParseError("ref field requires a lifetime or a self path", fstart.span);
      const auto& root = expect(TokenKind::Ident, "self");
      if (root.lexeme != "self") throw ParseError("expected self as the field owner", root.span);
      expect(TokenKind::Dot, "`.`");
      do {
        const auto& member = expect(TokenKind::Ident, "field name");
        if (!f.self_path.empty()) f.self_path.push_back('.');
        f.self_path += member.lexeme;
        f.span.end = member.span.end;
      } while (match(TokenKind::Dot));
    }
    fields.push_back(std::move(f));
    (void)match(TokenKind::Comma); // permissive optional comma
  }

  const Token& rb = expect(TokenKind::RBrace, "`}`");

  st.annotations = std::move(annotations);
  st.name = name.lexeme;
  st.fields = std::move(fields);
  st.span = parser_values::make_span(kw.span.start, rb.span.end, kw.span.source_path);
  return st;
}

Enum Parser::parse_enum(std::vector<std::string> annotations) {
  const Token& kw = expect(TokenKind::KwEnum, "`enum`");
  const Token& name = expect(TokenKind::Ident, "enum name");
  const std::vector<std::string> type_params = parse_type_param_names();
  expect(TokenKind::LBrace, "`{`");

  std::vector<Variant> vars;
  while (!at(TokenKind::RBrace)) {
    const Token& vname = expect(TokenKind::Ident, "variant name");
    expect(TokenKind::LParen, "`(`");
    Type payload = parse_type();
    const Token& rp = expect(TokenKind::RParen, "`)`");
    Variant v;
    v.name = vname.lexeme;
    v.payload = std::move(payload);
    v.span = parser_values::make_span(vname.span.start, rp.span.end, vname.span.source_path);
    vars.push_back(std::move(v));
    (void)match(TokenKind::Comma); // permissive optional comma
  }
  const Token& rb = expect(TokenKind::RBrace, "`}`");

  Enum en;
  en.annotations = std::move(annotations);
  en.name = name.lexeme;
  en.type_params = type_params;
  en.variants = std::move(vars);
  en.span = parser_values::make_span(kw.span.start, rb.span.end, kw.span.source_path);
  return en;
}

} // namespace nebula::frontend
