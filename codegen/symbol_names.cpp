#include "codegen/symbol_names.hpp"

#include <algorithm>
#include <array>
#include <cctype>
#include <charconv>
#include <cstdint>
#include <stdexcept>

namespace nebula::codegen {

std::string stable_symbol_hash(std::string_view text) {
  std::uint64_t hash = 1469598103934665603ULL;
  for (const unsigned char ch : text) {
    hash ^= static_cast<std::uint64_t>(ch);
    hash *= 1099511628211ULL;
  }
  // A 64-bit hash needs at most 16 hex digits. Stream formatting can
  // insert locale-specific separators into a C++ identifier.
  std::array<char, 16> digits;
  const auto [end, error] = std::to_chars(digits.data(), digits.data() + digits.size(), hash, 16);
  if (error != std::errc{})
    throw std::runtime_error("cannot format C++ symbol hash");
  return std::string(digits.data(), end);
}

std::string sanitize_cpp_identifier_piece(std::string_view text) {
  std::string out;
  out.reserve(text.size());
  for (const char ch : text) {
    if (std::isalnum(static_cast<unsigned char>(ch)) != 0 || ch == '_') {
      out.push_back(ch);
    } else {
      out.push_back('_');
    }
  }
  if (out.empty())
    return "fn";
  if (std::isdigit(static_cast<unsigned char>(out.front())) != 0)
    out.insert(out.begin(), '_');
  return out;
}

std::string cpp_local_name(nir::VarId id, const std::string &name) {
  static constexpr std::string_view keywords[] = {
      "alignas", "alignof", "and", "and_eq", "asm", "auto", "bitand", "bitor", "bool", "break",
      "case", "catch", "char", "char16_t", "char32_t", "char8_t", "class", "co_await",
      "co_return", "co_yield", "compl", "concept", "const", "const_cast", "consteval",
      "constexpr", "constinit", "continue", "decltype", "default", "delete", "do", "double",
      "dynamic_cast", "else", "enum", "explicit", "export", "extern", "false", "float", "for",
      "friend", "goto", "if", "inline", "int", "long", "mutable", "namespace", "new", "noexcept",
      "not", "not_eq", "nullptr", "operator", "or", "or_eq", "private", "protected", "public",
      "register", "reinterpret_cast", "requires", "return", "short", "signed", "sizeof", "static",
      "static_assert", "static_cast", "struct", "switch", "template", "this", "thread_local",
      "throw", "true", "try", "typedef", "typeid", "typename", "union", "unsigned", "using",
      "virtual", "void", "volatile", "wchar_t", "while", "xor", "xor_eq"};
  static_assert(std::ranges::is_sorted(keywords));
  // Reserve the escape namespace as well, so a user spelling cannot
  // impersonate another variable after lowering or closure lifting.
  if (name.starts_with("__nb_") || name.starts_with("__nebula_borrow_") ||
      name.starts_with("nebula_local_") || std::ranges::binary_search(keywords, name))
    return "nebula_local_" + std::to_string(id);
  return name;
}

std::string emitted_cpp_function_name(const nebula::nir::Function &fn) {
  if (fn.is_extern)
    return fn.name;
  const std::string identity = nebula::nir::function_identity(fn);
  return "__nebula_fn_" + stable_symbol_hash(identity) + "_" +
         sanitize_cpp_identifier_piece(fn.name);
}

} // namespace nebula::codegen
