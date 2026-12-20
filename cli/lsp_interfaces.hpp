#pragma once

#include "cli/lsp_symbols.hpp"
#include "frontend/typed_ast.hpp"

#include <optional>
#include <span>
#include <string>
#include <vector>

namespace nebula::cli::lsp {

inline std::string interface_title(const frontend::Interface& decl) {
  std::string text = "interface " + decl.name + "<";
  for (std::size_t i = 0; i < decl.type_params.size(); ++i) {
    if (i) text += ", ";
    text += decl.type_params[i];
  }
  return text + ">";
}

// A method is addressable through its qualified site, never by a bare
// identifier that could shadow a same-named top-level function.
inline void append_interface_members(const SourceFile& source, const std::string& owner,
                                     std::span<const frontend::Function> methods,
                                     std::vector<SymbolDefinition>& out, const auto& describe) {
  for (const auto& method : methods) {
    out.push_back({owner + "." + method.name, owner + " " + describe(method),
                   source.package_name, source.module_name, method.span, method.span,
                   SymbolKind::InterfaceMethod, std::nullopt, std::nullopt, std::nullopt, false});
  }
}

// All specializations of a generic body share the same source span. Jump to
// an implementation only when every concrete call selects the same one.
// With no unique selection, the interface signature is the common definition.
inline const SymbolDefinition* interface_method_at(const frontend::TProgram& program,
                                                    std::span<const SymbolDefinition> symbols,
                                                    const auto& matches) {
  const auto same = [](const frontend::Span& a, const frontend::Span& b) {
    return a.source_path == b.source_path && a.start.offset == b.start.offset &&
           a.end.offset == b.end.offset;
  };
  const frontend::Span* declaration = nullptr;
  const frontend::Span* selected = nullptr;
  for (const auto& site : program.interface_sites) {
    if (!matches(site.token)) continue;
    declaration = &site.requirement;
    if (!site.implementation) continue;
    if (selected && !same(*selected, *site.implementation)) {
      selected = nullptr;
      break;
    }
    selected = &*site.implementation;
  }
  if (!declaration) return nullptr;
  for (const auto& symbol : symbols) {
    if (symbol.kind == SymbolKind::InterfaceMethod &&
        same(symbol.span, selected ? *selected : *declaration)) return &symbol;
  }
  return nullptr;
}

} // namespace nebula::cli::lsp
