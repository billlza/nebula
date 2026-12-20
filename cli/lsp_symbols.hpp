#pragma once

#include "lsp_positions.hpp"

#include "frontend/source.hpp"
#include "frontend/token.hpp"

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

namespace nebula::cli::lsp {

using frontend::QualifiedName;
using frontend::SourceFile;

enum class SymbolKind : std::uint8_t {
  Function, Struct, Enum, EnumVariant, Ui, Local, Interface, InterfaceMethod
};

// A declaration span begins at its keyword, or at the name for an enum
// variant. Use the original tokens so comments and repeated names cannot be
// mistaken for the identifier. Call in source order, parent before children.
class OutlineCursor {
public:
  OutlineCursor(std::string_view text, std::span<const frontend::Token> tokens)
      : columns(text), tokens_(tokens) {}

  const frontend::Span &identifier(const frontend::Span &declaration,
                                   std::string_view name, SymbolKind kind) {
    using frontend::TokenKind;
    const auto offset = declaration.start.offset;
    while (!tokens_.empty() && tokens_.front().span.start.offset < offset)
      tokens_ = tokens_.subspan(1);
    if (tokens_.empty() || tokens_.front().span.start.offset != offset)
      throw std::logic_error("document symbol has no declaration token");

    const auto first = tokens_.front().kind;
    const std::size_t index = kind == SymbolKind::EnumVariant ? 0
        : (first == TokenKind::KwExtern || first == TokenKind::KwAsync) ? 2 : 1;
    if (index >= tokens_.size() || tokens_[index].kind != TokenKind::Ident ||
        tokens_[index].lexeme != name || tokens_[index].span.end.offset > declaration.end.offset)
      throw std::logic_error("document symbol name disagrees with its declaration");
    return tokens_[index].span;
  }

  Utf16Columns columns;

private:
  std::span<const frontend::Token> tokens_;
};

struct SymbolDefinition {
  std::string name;
  std::string detail;
  std::string package_name;
  std::string module_name;
  nebula::frontend::Span span;
  nebula::frontend::Span visibility;
  SymbolKind kind = SymbolKind::Local;
  std::optional<QualifiedName> qualified_name;
  std::optional<QualifiedName> owner_qualified_name;
  std::optional<std::uint32_t> variant_index;
  bool local = false;
};

inline bool symbol_less(const SymbolDefinition &lhs, const SymbolDefinition &rhs) {
  if (lhs.name != rhs.name) return lhs.name < rhs.name;
  if (lhs.local != rhs.local) return lhs.local > rhs.local;
  if (lhs.span.source_path != rhs.span.source_path) return lhs.span.source_path < rhs.span.source_path;
  if (lhs.span.start.line != rhs.span.start.line) return lhs.span.start.line < rhs.span.start.line;
  if (lhs.span.start.col != rhs.span.start.col) return lhs.span.start.col < rhs.span.start.col;
  return lhs.detail < rhs.detail;
}

// Workspace search matches names, signatures and the package::module path.
// The path is shared by every global declaration from one source file.
class WorkspaceQuery {
public:
  explicit WorkspaceQuery(std::string_view query) : needle_(lower(query)) {}

  bool matches_container(const SourceFile &source) const {
    return needle_.empty() || contains(source.package_name + "::" + source.module_name);
  }

  bool matches_declaration(const SymbolDefinition &symbol) const {
    return contains(symbol.name) || contains(symbol.detail);
  }

private:
  static std::string lower(std::string_view text) {
    std::string out(text);
    for (char &ch : out)
      ch = static_cast<char>(std::tolower(static_cast<unsigned char>(ch)));
    return out;
  }

  bool contains(std::string_view text) const {
    return text.size() >= needle_.size() && lower(text).find(needle_) != std::string::npos;
  }

  std::string needle_;
};

// All pointers and string views borrow the request's completed symbol list.
// Each group holds one spelling, with locals from the requested file only.
class NamedSymbols {
  friend class DocumentSymbols;
  friend NamedSymbols named_symbols(std::span<const SymbolDefinition>, std::string_view,
                                    std::string_view);
  using Position = std::pair<int, int>;

  static Position position(const frontend::SourcePos &point) { return {point.line, point.col}; }

  struct Local {
    const SymbolDefinition *symbol;
    Position maximum_end;
  };

  void add(const SymbolDefinition &symbol, std::string_view path) {
    if (!symbol.local) {
      globals_.push_back(&symbol);
    } else if (symbol.span.source_path == path) {
      locals_.push_back({&symbol, position(symbol.visibility.end)});
    }
  }

  void prepare() {
    // Newer declarations shadow older ones only inside their visibility
    // interval. Stable sorting preserves the first declaration on a tie.
    if (locals_.size() < 2)
      return;
    std::stable_sort(locals_.begin(), locals_.end(), [](const Local &a, const Local &b) {
      return position(a.symbol->span.start) > position(b.symbol->span.start);
    });
    Position end{};
    for (auto it = locals_.rbegin(); it != locals_.rend(); ++it) {
      end = std::max(end, it->maximum_end);
      it->maximum_end = end;
    }
  }

public:
  const SymbolDefinition *qualified(const QualifiedName &name) const {
    for (const auto *symbol : globals_) {
      if (symbol->qualified_name == name)
        return symbol;
    }
    return nullptr;
  }

  const SymbolDefinition *variant(const QualifiedName &owner,
                                  std::optional<std::uint32_t> index) const {
    for (const auto *symbol : globals_) {
      if (symbol->kind != SymbolKind::EnumVariant || symbol->owner_qualified_name != owner)
        continue;
      if (index && symbol->variant_index && index != symbol->variant_index)
        continue;
      return symbol;
    }
    return nullptr;
  }

  const SymbolDefinition *resolve(const SourceFile *source, std::string_view path,
                                  int line_zero_based, int column_zero_based,
                                  bool function_declaration = false) const {
    // A zero-payload variant may share its spelling with a function.
    if (function_declaration) {
      for (const auto *symbol : globals_) {
        if (symbol->kind == SymbolKind::Function && symbol->span.source_path == path)
          return symbol;
      }
      return nullptr;
    }
    const Position cursor{line_zero_based + 1, column_zero_based + 1};
    auto it = std::lower_bound(locals_.begin(), locals_.end(), cursor,
                               [](const Local &binding, Position point) {
                                 return position(binding.symbol->span.start) > point;
                               });
    // maximum_end bounds every remaining interval, including an outer scope
    // whose declaration precedes a nested binding that is no longer visible.
    for (; it != locals_.end() && cursor < it->maximum_end; ++it) {
      const auto &visible = it->symbol->visibility;
      if (position(visible.start) <= cursor && cursor < position(visible.end))
        return it->symbol;
    }
    if (globals_.empty())
      return nullptr;
    if (source) {
      for (const auto *symbol : globals_) {
        if (symbol->package_name == source->package_name &&
            symbol->module_name == source->module_name)
          return symbol;
      }
      for (const std::string_view import_name : source->resolved_imports) {
        const auto sep = import_name.find("::");
        if (sep == std::string_view::npos)
          continue;
        const SymbolDefinition *match = nullptr;
        for (const auto *symbol : globals_) {
          if (symbol->package_name != import_name.substr(0, sep) ||
              symbol->module_name != import_name.substr(sep + 2))
            continue;
          if (match)
            return nullptr;
          match = symbol;
        }
        if (match)
          return match;
      }
    }
    for (const auto *symbol : globals_) {
      if (symbol->span.source_path == path)
        return symbol;
    }
    return globals_.size() == 1 ? globals_.front() : nullptr;
  }

private:
  std::vector<const SymbolDefinition *> globals_;
  std::vector<Local> locals_;
};

// A point request needs a single bucket. Full-document highlighting reuses
// the same lookup rules after grouping every name in one pass.
inline NamedSymbols named_symbols(std::span<const SymbolDefinition> symbols, std::string_view name,
                                  std::string_view path = {}) {
  NamedSymbols group;
  for (const auto &symbol : symbols) {
    if (symbol.name == name)
      group.add(symbol, path);
  }
  group.prepare();
  return group;
}

class DocumentSymbols {
public:
  DocumentSymbols(std::span<const SymbolDefinition> symbols, std::string_view path) {
    for (const auto &symbol : symbols)
      by_name_[symbol.name].add(symbol, path);
    for (auto &entry : by_name_)
      entry.second.prepare();
  }

  const NamedSymbols &lookup(std::string_view name) const {
    const auto it = by_name_.find(name);
    return it == by_name_.end() ? empty_ : it->second;
  }

private:
  std::unordered_map<std::string_view, NamedSymbols> by_name_;
  NamedSymbols empty_;
};

inline const NamedSymbols &named_symbols(const DocumentSymbols &symbols, std::string_view name) {
  return symbols.lookup(name);
}

} // namespace nebula::cli::lsp
