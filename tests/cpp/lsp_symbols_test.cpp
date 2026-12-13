#include "cli/lsp_symbols.hpp"

#include <iostream>
#include <span>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

using nebula::cli::lsp::DocumentSymbols;
using nebula::cli::lsp::named_symbols;
using nebula::cli::lsp::SymbolDefinition;
using nebula::cli::lsp::SymbolKind;
using nebula::frontend::QualifiedName;
using nebula::frontend::SourceFile;

SymbolDefinition local(std::string path, int declaration, int begin, int end) {
  SymbolDefinition result;
  result.name = "value";
  result.local = true;
  result.span = {{0, declaration, 3}, {0, declaration, 8}, path};
  result.visibility = {{0, begin, 1}, {0, end, 1}, path};
  return result;
}

SymbolDefinition global(std::string module, std::string path) {
  SymbolDefinition result;
  result.name = "value";
  result.kind = SymbolKind::Function;
  result.package_name = "example";
  result.module_name = module;
  result.qualified_name = QualifiedName{result.package_name, module, result.name};
  result.span.set_source_path(path);
  return result;
}

void check_scopes() {
  const SourceFile file{"current.nb", "", "example", "current", {"example::api"}};
  const std::vector<SymbolDefinition> symbols{
    local(file.path, 8, 7, 11),   local(file.path, 3, 2, 21), local("peer.nb", 14, 1, 25),
    local(file.path, 12, 12, 13), local(file.path, 8, 7, 12), global("api", "api.nb")};
  const DocumentSymbols index(symbols, file.path);
  const auto one = named_symbols(symbols, "value", file.path);
  const auto check = [&](int line, int col, std::size_t expected) {
    const auto &match = symbols.at(expected);
    if (index.lookup("value").resolve(&file, file.path, line - 1, col - 1) != &match ||
        one.resolve(&file, file.path, line - 1, col - 1) != &match)
      throw std::runtime_error("wrong binding at source line " + std::to_string(line));
  };
  check(2, 6, 5); // Before the first declaration.
  check(3, 3, 1);
  check(8, 2, 1);  // Later declaration starts in column three.
  check(8, 3, 0);  // First equal-position candidate wins.
  check(11, 1, 4); // The first tied candidate has expired.
  check(12, 1, 1);
  check(12, 3, 3);
  check(14, 3, 1); // The inner and peer-file locals must not hide the outer one.
  check(21, 1, 5);
  if (index.lookup("missing").resolve(&file, file.path, 1, 1) != nullptr)
    throw std::runtime_error("unbound name resolved");
}

void check_imports() {
  const SourceFile file{"current.nb", "", "example", "current", {"example::api", "example::alt"}};
  const std::vector<SymbolDefinition> declarations{global("alt", "alt.nb"), global("api", "api.nb"),
                                                   global("api", "other.nb"),
                                                   global("current", "current.nb")};
  for (const std::size_t count : {2U, 3U, 4U}) {
    const DocumentSymbols index(std::span<const SymbolDefinition>(declarations).first(count),
                                file.path);
    const auto &matches = index.lookup("value");
    const auto *expected = count == 2 ? &declarations[1] : count == 3 ? nullptr : &declarations[3];
    if (matches.resolve(&file, file.path, 0, 0) != expected)
      throw std::runtime_error("import order, ambiguity or current module precedence changed");
    if (matches.qualified({"example", "alt", "value"}) != &declarations[0])
      throw std::runtime_error("wrong qualified function");
  }
}

} // namespace

int main() {
  try {
    check_scopes();
    check_imports();
  } catch (const std::exception &error) {
    std::cerr << "lsp_symbols_test: " << error.what() << '\n';
    return 1;
  }
  std::cout << "lsp-symbol-tests-ok\n";
  return 0;
}
