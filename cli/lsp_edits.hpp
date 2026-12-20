#pragma once

#include "lsp_reference_sites.hpp"
#include "lsp_symbols.hpp"

#include "frontend/lexer.hpp"

#include <algorithm>
#include <cctype>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <type_traits>
#include <variant>

namespace nebula::cli::lsp {

struct SemanticTarget {
  enum class Kind : std::uint8_t { Symbol, EnumVariant };

  Kind kind = Kind::Symbol;
  QualifiedName symbol{};
  std::string variant_name;
  std::optional<std::uint32_t> variant_index;
};

inline std::optional<SemanticTarget> resolve_semantic_reference(const frontend::TExpr &expr,
                                                                ReferenceSite::Kind kind,
                                                                const std::string &ident) {
  // Pattern sites borrow the matched expression's span. Its result type owns
  // the variant even when the subject is itself a call or a constructor.
  if (kind == ReferenceSite::Kind::PatternVariant) {
    if (expr.ty.kind != frontend::Ty::Kind::Enum || !expr.ty.qualified_name)
      return std::nullopt;
    return SemanticTarget{SemanticTarget::Kind::EnumVariant, *expr.ty.qualified_name, ident,
                          std::nullopt};
  }
  return std::visit(
    [&](auto &&node) -> std::optional<SemanticTarget> {
      using N = std::decay_t<decltype(node)>;
      if constexpr (std::is_same_v<N, frontend::TExpr::Call>) {
        if (node.resolved_callee.has_value()) {
          auto symbol = *node.resolved_callee;
          // Specializations have distinct analysis identities but share a source declaration.
          if (node.specialized) symbol.local_name = node.callee;
          return SemanticTarget{
            SemanticTarget::Kind::Symbol, std::move(symbol), {}, std::nullopt};
        }
      } else if constexpr (std::is_same_v<N, frontend::TExpr::Construct>) {
        if (!node.resolved_type.has_value())
          return std::nullopt;
        if (node.variant_name.has_value()) {
          return SemanticTarget{SemanticTarget::Kind::EnumVariant, *node.resolved_type,
                                *node.variant_name, node.variant_index};
        }
        return SemanticTarget{SemanticTarget::Kind::Symbol, *node.resolved_type, {}, std::nullopt};
      } else if constexpr (std::is_same_v<N, frontend::TExpr::VarRef>) {
        if (node.top_level_symbol.has_value()) {
          return SemanticTarget{
            SemanticTarget::Kind::Symbol, *node.top_level_symbol, {}, std::nullopt};
        }
      }
      return std::nullopt;
    },
    expr.node);
}

inline bool declares_function(std::span<const frontend::Token> tokens, std::size_t index) {
  return index > 0 && tokens[index - 1].kind == frontend::TokenKind::KwFn;
}

inline bool valid_identifier(std::string_view name) {
  if (name.empty())
    return false;
  const auto first = static_cast<unsigned char>(name.front());
  if (!std::isalpha(first) && first != '_')
    return false;
  for (char raw : name) {
    const auto ch = static_cast<unsigned char>(raw);
    if (!std::isalnum(ch) && ch != '_')
      return false;
  }
  const auto tokens = frontend::Lexer(name).lex_all();
  return tokens.size() == 2 && tokens.front().kind == frontend::TokenKind::Ident &&
         tokens.front().lexeme == name;
}

inline bool same_symbol(const SymbolDefinition &lhs, const SymbolDefinition &rhs) {
  if (lhs.kind != rhs.kind || lhs.span.source_path != rhs.span.source_path || lhs.name != rhs.name)
    return false;
  if (lhs.kind == SymbolKind::EnumVariant)
    return lhs.owner_qualified_name == rhs.owner_qualified_name &&
           lhs.variant_index == rhs.variant_index;
  return lhs.qualified_name == rhs.qualified_name;
}

// The source list outlives the complete request. Only calls with a typechecked
// receiver may omit the mapped prefix from their edit.
struct SymbolUse {
  const SourceFile &source;
  frontend::Span span;
  std::size_t prefix_size = 0;
  bool declaration = false;
};

inline std::optional<std::size_t> method_prefix(const SymbolDefinition &symbol,
                                                std::string_view member) {
  if (symbol.kind != SymbolKind::Function || symbol.name.size() <= member.size() ||
      !symbol.name.ends_with(member))
    return std::nullopt;
  const auto length = symbol.name.size() - member.size();
  if (symbol.name[length - 1] != '_')
    return std::nullopt;
  return length;
}

inline bool may_use(const SymbolDefinition &target, const SourceFile &source) {
  if (source.path == target.span.source_path || source.text.find(target.name) != std::string::npos)
    return true;
  const auto split = target.name.rfind('_');
  return target.kind == SymbolKind::Function && split != std::string::npos &&
         source.text.find('.') != std::string::npos &&
         source.text.find(std::string_view(target.name).substr(split + 1)) != std::string::npos;
}

inline bool matches_reference(const SymbolDefinition &target, const SourceFile &definition,
                              const SemanticTarget &reference) {
  // A standalone caller and its imports use the caller's implicit package name.
  // Compare against the defining path in that exact compilation.
  if (definition.package_name != reference.symbol.package_name ||
      definition.module_name != reference.symbol.module_name)
    return false;
  if (target.kind == SymbolKind::EnumVariant)
    return reference.kind == SemanticTarget::Kind::EnumVariant && target.owner_qualified_name &&
           target.owner_qualified_name->local_name == reference.symbol.local_name &&
           target.name == reference.variant_name &&
           (!reference.variant_index || reference.variant_index == target.variant_index);
  return reference.kind == SemanticTarget::Kind::Symbol &&
         target.name == reference.symbol.local_name;
}

inline std::optional<std::string> replacement_name(const SymbolDefinition &target,
                                                   std::span<const SymbolDefinition> symbols,
                                                   std::span<const SymbolUse> uses,
                                                   const SymbolUse &selected,
                                                   const std::string &requested) {
  // Invoking rename on p.len edits the member name. Invoking it on
  // Point_len edits the full function name, which must retain the receiver prefix.
  if (std::none_of(uses.begin(), uses.end(), [](const auto &use) { return use.declaration; }))
    return std::nullopt;
  std::string full = target.name.substr(0, selected.prefix_size) + requested;
  const SourceFile *current = nullptr;
  NamedSymbols names;
  for (const auto &use : uses) {
    // A direct reference or a function value can be captured by an existing
    // local even if the resulting program would still pass type checking.
    if (current != &use.source) {
      current = &use.source;
      names = named_symbols(symbols, full, current->path);
    }
    if (!use.declaration && !use.prefix_size) {
      const auto &start = use.span.start;
      const auto *existing = names.resolve(current, current->path, start.line - 1, start.col - 1);
      if (existing && !same_symbol(*existing, target) &&
          (existing->local || existing->span.source_path == current->path))
        return std::nullopt;
    }
    if (use.prefix_size == 0)
      continue;
    const auto prefix = std::string_view(target.name).substr(0, use.prefix_size);
    if (!full.starts_with(prefix) ||
        !valid_identifier(std::string_view(full).substr(use.prefix_size)))
      return std::nullopt;
  }
  for (const auto &candidate : symbols) {
    if (candidate.local || candidate.name != full ||
        candidate.package_name != target.package_name ||
        candidate.module_name != target.module_name || same_symbol(target, candidate))
      continue;
    if (target.kind == SymbolKind::Function ||
        (candidate.kind == SymbolKind::EnumVariant &&
         candidate.owner_qualified_name == target.owner_qualified_name))
      return std::nullopt;
  }
  return full;
}

} // namespace nebula::cli::lsp
