#pragma once

#include <cstddef>
#include <vector>

namespace nebula::frontend {

// Named lifetimes are erased after checking. Parameter positions are stable
// under generic substitution and across module boundaries.
struct BorrowContract {
  std::vector<std::size_t> bounded;
  std::vector<std::size_t> result_sources;

  bool record_result = false;

  bool returns_loan() const { return !result_sources.empty(); }
  bool returns_ref() const { return returns_loan() && !record_result; }
};

} // namespace nebula::frontend
