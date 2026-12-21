#pragma once

#include <algorithm>
#include <cstddef>
#include <string>
#include <vector>

namespace nebula::frontend {

// Named lifetimes are erased after checking. Parameter positions are stable
// under generic substitution and across module boundaries.
struct LoanSource {
  std::size_t parameter;
  std::string path; // Empty for the whole input.
};

enum class CaptureMode { Snapshot, Shared, Exclusive, Copy, SharedState };

constexpr bool is_capture_loan(CaptureMode mode) {
  return mode == CaptureMode::Shared || mode == CaptureMode::Exclusive;
}

constexpr bool takes_owned_copy(CaptureMode mode) {
  return mode == CaptureMode::Copy || mode == CaptureMode::SharedState;
}

inline bool has_capture_loans(const std::vector<CaptureMode>& modes) {
  return std::ranges::any_of(modes, is_capture_loan);
}

struct BorrowContract {
  bool scoped_async = false;
  // One set per reference leaf in declaration order. References that
  // share a lifetime also share the same immutable source set.
  std::vector<std::vector<LoanSource>> groups;
  std::vector<std::size_t> output_groups;
  std::vector<bool> shared_inputs;
  bool shared_result = false;

  bool reads(std::size_t i) const { return i < shared_inputs.size() && shared_inputs[i]; }
  const auto& origins(std::size_t output) const { return groups.at(output_groups.at(output)); }

  std::vector<std::size_t> bounded;
  std::vector<std::size_t> result_sources;

  bool record_result = false;
  bool closure_result = false;
  bool owned_result = false; // All reachable return layouts have value semantics.

  bool returns_loan() const { return !result_sources.empty(); }
  bool returns_ref() const { return returns_loan() && !record_result && !closure_result; }
};

} // namespace nebula::frontend
