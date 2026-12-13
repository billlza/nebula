#pragma once

#include "frontend/token.hpp"

#include <algorithm>
#include <cstddef>
#include <limits>
#include <span>
#include <vector>

namespace nebula::cli::format {

inline constexpr std::size_t kUnmappedToken = std::numeric_limits<std::size_t>::max();

namespace detail {

using Tokens = std::span<const frontend::Token>;

inline bool equivalent(const frontend::Token &a, const frontend::Token &b) {
  using frontend::TokenKind;
  if (a.kind != b.kind) return false;
  if (a.kind == TokenKind::Ident || a.kind == TokenKind::StringLit) return a.lexeme == b.lexeme;
  return true;
}

// The canonical alignment always matches equal tokens immediately. At a mismatch
// it drops an original token on ties. If either sequence is a subsequence of the
// other, matching it greedily gives exactly that path, even for repeated tokens.
inline bool match_subsequence(Tokens a, Tokens b, std::span<std::size_t> result,
                              std::size_t offset) {
  std::size_t i = 0;
  std::size_t j = 0;
  while (i < a.size() && j < b.size()) {
    if (equivalent(a[i], b[j])) {
      result[i] = offset + j;
      ++i;
      ++j;
    } else if (a.size() > b.size()) {
      ++i;
    } else {
      ++j;
    }
  }
  if (a.size() > b.size() ? j == b.size() : i == a.size()) return true;
  std::ranges::fill(result.first(i), kUnmappedToken);
  return false;
}

// Along with the suffix edit distance, propagate the column where the chosen
// path first reaches the middle source row. A length-only split would lose the
// tie rule when duplicate tokens can be matched on either side of that row.
struct Crossing {
  std::size_t distance = 0;
  std::size_t column = 0;
  std::size_t suffix_distance = 0;
};

inline Crossing middle_crossing(Tokens a, Tokens b, std::size_t budget,
                                std::span<Crossing> row) {
  const auto n = a.size();
  const auto m = b.size();
  const auto deletions = (budget + n - m) / 2;
  const auto insertions = (budget + m - n) / 2;

  // An alignment within budget cannot stray outside these diagonals. The
  // starting budget is at least |n-m|, and never larger than n+m.
  for (std::size_t j = n - deletions; j <= m; ++j) row[j] = {m - j, 0, 0};
  for (std::size_t i = n; i-- > 0;) {
    const auto left = i > deletions ? i - deletions : 0;
    const auto right = std::min(m, i + insertions);
    Crossing diagonal = right < m ? row[right + 1] : Crossing{};
    for (std::size_t j = right + 1; j-- > left;) {
      const auto below = row[j];
      if (j < m && equivalent(a[i], b[j])) {
        row[j] = diagonal;
      } else {
        // Down skips an original token, right skips a formatted token.
        if (j < right && (i == j + deletions || below.distance > row[j + 1].distance))
          row[j] = row[j + 1];
        ++row[j].distance;
      }
      if (i == n / 2) {
        row[j].column = j;
        row[j].suffix_distance = row[j].distance;
      }
      diagonal = below;
    }
  }
  return row[0];
}

inline void align(Tokens a, Tokens b, std::span<std::size_t> result, std::size_t offset,
                  std::size_t budget, std::vector<Crossing> &row) {
  std::size_t prefix = 0;
  while (prefix < a.size() && prefix < b.size() && equivalent(a[prefix], b[prefix])) {
    result[prefix] = offset + prefix;
    ++prefix;
  }
  a = a.subspan(prefix);
  b = b.subspan(prefix);
  result = result.subspan(prefix);
  offset += prefix;
  if (a.empty() || b.empty()) return;
  if (a.size() != b.size() && match_subsequence(a, b, result, offset)) return;
  if (a.size() == 1 || b.size() == 1) return;

  const auto total = a.size() + b.size();
  if (row.size() <= b.size()) row.resize(b.size() + 1);
  budget = std::min(budget, total);
  auto split = middle_crossing(a, b, budget, row);
  // A path outside the band costs more than the budget. Widen only when
  // necessary, up to the full row. Both children then know their exact cost.
  while (split.distance > budget) {
    budget = std::min(total, budget * 2);
    split = middle_crossing(a, b, budget, row);
  }
  const auto mid = a.size() / 2;
  align(a.first(mid), b.first(split.column), result.first(mid), offset,
        split.distance - split.suffix_distance, row);
  align(a.subspan(mid), b.subspan(split.column), result.subspan(mid), offset + split.column,
        split.suffix_distance, row);
}

} // namespace detail

// Map original tokens to the same deterministic longest common subsequence as
// the full suffix table. Scratch space is one row, reused across both halves.
inline std::vector<std::size_t> align_tokens(detail::Tokens original, detail::Tokens formatted) {
  const auto n = original.size();
  const auto m = formatted.size();
  const auto gap = n > m ? n - m : m - n;
  std::vector<std::size_t> result(n, kUnmappedToken);
  std::vector<detail::Crossing> row;
  detail::align(original, formatted, result, 0, 2 * std::max<std::size_t>(gap, 1), row);
  return result;
}

} // namespace nebula::cli::format
