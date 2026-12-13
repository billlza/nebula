#include "cli/format_alignment.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <iostream>
#include <string>
#include <utility>
#include <vector>

namespace {

using nebula::cli::format::align_tokens;
using nebula::cli::format::kUnmappedToken;
using nebula::frontend::Token;
using nebula::frontend::TokenKind;
using Tokens = std::vector<Token>;

// Small-input oracle for the original formatter's suffix LCS and tie rule.
// Keep this independent of the optimized algorithm and its token predicate.
std::vector<std::size_t> reference(const Tokens &a, const Tokens &b) {
  const auto equal = [](const Token &x, const Token &y) {
    if (x.kind != y.kind) return false;
    switch (x.kind) {
    case TokenKind::Ident:
    case TokenKind::StringLit: return x.lexeme == y.lexeme;
    default: return true;
    }
  };
  const auto n = a.size();
  const auto m = b.size();
  std::vector<std::size_t> table((n + 1) * (m + 1));
  auto at = [&](std::size_t i, std::size_t j) -> std::size_t & {
    return table[i * (m + 1) + j];
  };
  for (std::size_t i = n; i-- > 0;)
    for (std::size_t j = m; j-- > 0;)
      at(i, j) = equal(a[i], b[j]) ? 1 + at(i + 1, j + 1) : std::max(at(i + 1, j), at(i, j + 1));

  std::vector<std::size_t> result(n, kUnmappedToken);
  std::size_t i = 0;
  std::size_t j = 0;
  while (i < n && j < m) {
    if (equal(a[i], b[j])) {
      result[i] = j;
      ++i;
      ++j;
    } else if (at(i + 1, j) >= at(i, j + 1)) {
      ++i;
    } else {
      ++j;
    }
  }
  return result;
}

bool compare(const Tokens &a, const Tokens &b) {
  if (align_tokens(a, b) == reference(a, b)) return true;
  std::cerr << "formatter anchor mismatch for";
  for (const auto &token : a) std::cerr << ' ' << token.lexeme;
  std::cerr << " versus";
  for (const auto &token : b) std::cerr << ' ' << token.lexeme;
  std::cerr << '\n';
  return false;
}

bool check_small_sequences() {
  const std::array alphabet{Token{TokenKind::Ident, {}, "x"}, Token{TokenKind::Ident, {}, "y"},
                            Token{TokenKind::LParen, {}, "("}};
  std::vector<Tokens> sequences(1);
  std::size_t first = 0;
  for (int length = 1; length <= 5; ++length) {
    const auto end = sequences.size();
    for (std::size_t i = first; i < end; ++i) {
      for (const auto &token : alphabet) {
        auto value = sequences[i];
        value.push_back(token);
        sequences.push_back(std::move(value));
      }
    }
    first = end;
  }
  for (const auto &a : sequences)
    for (const auto &b : sequences)
      if (!compare(a, b)) return false;
  return true;
}

bool check_large_sequences() {
  // A square table for this edit would require over 16 GiB even with 32-bit lengths.
  const Token x{TokenKind::Ident, {}, "x"};
  const Token y{TokenKind::Ident, {}, "y"};
  const Token z{TokenKind::Ident, {}, "z"};
  constexpr std::size_t count = 65536;
  Tokens a(count, x);
  Tokens b(count, x);
  a.front() = y;
  b.back() = z;
  const auto mixed = align_tokens(a, b);
  if (mixed.size() != count || mixed.front() != kUnmappedToken) return false;
  for (std::size_t i = 1; i < count; ++i)
    if (mixed[i] != i - 1) return false;

  b = a;
  b.insert(b.begin(), count, z);
  const auto inserted = align_tokens(a, b);
  const auto removed = align_tokens(b, a);
  if (inserted.size() != count || removed.size() != 2 * count) return false;
  for (std::size_t i = 0; i < count; ++i) {
    if (inserted[i] != i + count || removed[i] != kUnmappedToken || removed[i + count] != i)
      return false;
  }
  return true;
}

} // namespace

int main() {
  const Token a{TokenKind::StringLit, {}, "apple"};
  const Token b{TokenKind::StringLit, {}, "pear"};
  const Token one{TokenKind::IntLit, {}, "1"};
  const Token two{TokenKind::IntLit, {}, "2"};
  if (!compare({a, b, one, b}, {b, a, two, a}) || !compare(Tokens(96, a), Tokens(96, b)) ||
      !check_small_sequences())
    return 1;
  if (!check_large_sequences()) {
    std::cerr << "large formatter token alignment changed\n";
    return 1;
  }
  return 0;
}
