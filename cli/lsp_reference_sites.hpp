#pragma once

#include "frontend/ast.hpp"
#include "frontend/token.hpp"
#include "frontend/typed_ast.hpp"

#include <algorithm>
#include <cstddef>
#include <functional>
#include <map>
#include <span>
#include <string_view>
#include <tuple>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::cli::lsp {

using frontend::Block;
using frontend::Expr;
using frontend::Pattern;
using frontend::Span;
using frontend::Stmt;

using PatternVisitor = std::function<void(const Pattern &, const Span &)>;

inline Span match_binding_scope(const frontend::ExprPtr &guard, Span body) {
  if (guard) body.start = guard->span.start;
  return body;
}

template <typename Fn>
void visit_source_block_exprs(const Block &block, Fn &&fn, const PatternVisitor &pattern = {});

template <typename Fn> void visit_source_exprs(const Expr &expr, Fn &&fn) {
  fn(expr);
  std::visit(
    [&](auto &&node) {
      using N = std::decay_t<decltype(node)>;
      if constexpr (std::is_same_v<N, Expr::Closure>) {
        if (node.function->body) visit_source_block_exprs(*node.function->body, fn);
      } else if constexpr (std::is_same_v<N, Expr::Call>) {
        for (const auto &arg : node.args)
          visit_source_exprs(*arg, fn);
      } else if constexpr (std::is_same_v<N, Expr::Field>) {
        visit_source_exprs(*node.base, fn);
      } else if constexpr (std::is_same_v<N, Expr::MethodCall>) {
        visit_source_exprs(*node.base, fn);
        for (const auto &arg : node.args)
          visit_source_exprs(*arg, fn);
      } else if constexpr (std::is_same_v<N, Expr::Binary>) {
        visit_source_exprs(*node.lhs, fn);
        visit_source_exprs(*node.rhs, fn);
      } else if constexpr (std::is_same_v<N, Expr::Unary> || std::is_same_v<N, Expr::Prefix> ||
                           std::is_same_v<N, Expr::Try> || std::is_same_v<N, Expr::Await>) {
        visit_source_exprs(*node.inner, fn);
      } else if constexpr (std::is_same_v<N, Expr::Match>) {
        visit_source_exprs(*node.subject, fn);
        for (const auto &arm : node.arms) {
          if (arm->guard) visit_source_exprs(*arm->guard, fn);
          visit_source_exprs(*arm->value, fn);
        }
      }
    },
    expr.node);
}

template <typename Fn> void visit_pattern_bindings(const Pattern &pattern, Fn &&visit) {
  for (auto *p = &pattern; p;) {
    const auto *variant = std::get_if<Pattern::Variant>(&p->node);
    if (!variant || !variant->payload) return;
    const auto &payload = *variant->payload;
    if (const auto *binding = std::get_if<Pattern::Variant::BindingPayload>(&payload)) {
      visit(binding->name, binding->binding_span);
    } else if (const auto *fields = std::get_if<Pattern::Variant::StructPayload>(&payload)) {
      for (const auto &field : fields->fields)
        if (!field.skip && field.binding_name) visit(*field.binding_name, field.binding_span);
    }
    p = variant->nested();
  }
}

template <typename Fn>
void visit_source_block_exprs(const Block &block, Fn &&fn, const PatternVisitor &pattern) {
  for (const auto &statement : block.stmts) {
    std::visit(
      [&](const auto &node) {
        using N = std::decay_t<decltype(node)>;
        if constexpr (std::is_same_v<N, Stmt::Let> || std::is_same_v<N, Stmt::LetStruct> ||
                      std::is_same_v<N, Stmt::Return> || std::is_same_v<N, Stmt::AssignVar> ||
                      std::is_same_v<N, Stmt::AssignField>) {
          visit_source_exprs(*node.value, fn);
        } else if constexpr (std::is_same_v<N, Stmt::ExprStmt>) {
          visit_source_exprs(*node.expr, fn);
        } else if constexpr (std::is_same_v<N, Stmt::Region> || std::is_same_v<N, Stmt::Unsafe>) {
          visit_source_block_exprs(node.body, fn, pattern);
        } else if constexpr (std::is_same_v<N, Stmt::If>) {
          visit_source_exprs(*node.cond, fn);
          visit_source_block_exprs(node.then_body, fn, pattern);
          if (node.else_body)
            visit_source_block_exprs(*node.else_body, fn, pattern);
        } else if constexpr (std::is_same_v<N, Stmt::For>) {
          visit_source_exprs(*node.start, fn);
          visit_source_exprs(*node.end, fn);
          visit_source_block_exprs(node.body, fn, pattern);
        } else if constexpr (std::is_same_v<N, Stmt::While>) {
          visit_source_exprs(*node.cond, fn);
          visit_source_block_exprs(node.body, fn, pattern);
        } else if constexpr (std::is_same_v<N, Stmt::Match>) {
          visit_source_exprs(*node.subject, fn);
          for (const auto &arm : node.arms) {
            if (pattern)
              pattern(arm.pattern, node.subject->span);
            if (arm.guard) visit_source_exprs(*arm.guard, fn);
            visit_source_block_exprs(arm.body, fn, pattern);
          }
        }
      },
      statement.node);
  }
}

// These spans borrow the request's parsed program. A nested site wins over
// a larger enclosing token. A tie preserves the parser's traversal order.
struct ReferenceSite {
  enum class Kind { Name, CallCallee, Method, PatternVariant };
  Kind kind = Kind::Name;
  const Span *expression = nullptr;
  std::size_t width = 0;

  void consider(Kind candidate, const Span &token, const Span &expr) noexcept {
    const auto size = token.end.offset - token.start.offset;
    if (!expression || size < width) {
      kind = candidate;
      expression = &expr;
      width = size;
    }
  }
};

template <typename Fn> void visit_reference_sites(const frontend::Program &program, Fn &&visit) {
  using Kind = ReferenceSite::Kind;
  const PatternVisitor pattern = [&](const Pattern &p, const Span &subject) {
    if (const auto *variant = std::get_if<Pattern::Variant>(&p.node))
      visit(variant->name, Kind::PatternVariant, variant->name_span, subject);
  };
  const auto scan = [&](const Expr &expr) {
    std::visit(
      [&](const auto &node) {
        using E = std::decay_t<decltype(node)>;
        if constexpr (std::is_same_v<E, Expr::Name>)
          visit(node.ident, Kind::Name, expr.span, expr.span);
        else if constexpr (std::is_same_v<E, Expr::Call>)
          visit(node.callee, Kind::CallCallee, node.callee_span, expr.span);
        else if constexpr (std::is_same_v<E, Expr::MethodCall>)
          visit(node.method, Kind::Method, node.method_span, expr.span);
        else if constexpr (std::is_same_v<E, Expr::Match>)
          for (const auto &arm : node.arms)
            pattern(arm->pattern, node.subject->span);
      },
      expr.node);
  };
  for (const auto &item : program.items) {
    const auto *function = std::get_if<frontend::Function>(&item.node);
    if (function && function->body)
      visit_source_block_exprs(*function->body, scan, pattern);
    if (const auto *impl = std::get_if<frontend::Implementation>(&item.node)) {
      for (const auto &method : impl->methods)
        if (method.body) visit_source_block_exprs(*method.body, scan, pattern);
    }
  }
}

inline auto span_key(const Span &span) {
  return std::tuple{span.start.line, span.start.col, span.end.line, span.end.col,
                    std::string_view(span.source_path.str())};
}

// Bulk requests use lexer order to associate each identifier with its site
// once. Point requests use the same visitor without allocating the index.
class TokenReferences {
public:
  TokenReferences(const frontend::Program &program, std::span<const frontend::Token> tokens)
      : sites_(tokens.size()) {
    visit_reference_sites(program, [&](std::string_view ident, ReferenceSite::Kind kind,
                                       const Span &token_span, const Span &expression) {
      auto it = std::lower_bound(tokens.begin(), tokens.end(), token_span.start.offset,
                                 [](const frontend::Token &token, std::size_t offset) {
                                   return token.span.start.offset < offset;
                                 });
      for (; it != tokens.end() && it->span.start.offset < token_span.end.offset; ++it) {
        if (it->kind == frontend::TokenKind::Ident && it->lexeme == ident)
          sites_[static_cast<std::size_t>(it - tokens.begin())].consider(kind, token_span,
                                                                         expression);
      }
    });
  }

  void add(const frontend::TNestedVariant &variant) {
    nested_variants_.emplace(variant.name_span.start.offset, &variant);
  }

  const frontend::TNestedVariant *nested_variant(const frontend::Token &token) const {
    const auto it = nested_variants_.find(token.span.start.offset);
    return it == nested_variants_.end() ? nullptr : it->second;
  }

  void add(const frontend::TExpr &expr) {
    // Several lowered expressions can share a span. Keep the first, as in a point lookup.
    typed_.try_emplace(span_key(expr.span), &expr);
  }

  const ReferenceSite &site(std::size_t index) const { return sites_.at(index); }

  const frontend::TExpr *lookup(const ReferenceSite &site) const {
    if (!site.expression)
      return nullptr;
    const auto it = typed_.find(span_key(*site.expression));
    return it == typed_.end() ? nullptr : it->second;
  }

private:
  std::vector<ReferenceSite> sites_;
  std::map<std::size_t, const frontend::TNestedVariant *> nested_variants_;
  std::map<decltype(span_key(std::declval<const Span &>())), const frontend::TExpr *> typed_;
};

} // namespace nebula::cli::lsp
