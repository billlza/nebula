#pragma once

#include <cstddef>
#include <memory>
#include <span>
#include <unordered_map>

namespace nebula::frontend {

// For unary constructors every pattern covers one prefix. Only descend where
// a source arm tests a payload, even if the matched enum is recursive.
class MatchCoverage {
public:
  struct Choice {
    std::size_t index;
    std::size_t alternatives;
  };

  // Guards can fail. Check reachability without recording even a partial
  // path, so missing-case diagnostics see only unconditional coverage.
  bool useful(std::span<const Choice> path) const {
    if (complete_) return false;
    if (path.empty()) return true;
    const auto* next = child(path.front().index);
    return !next || next->useful(path.subspan(1));
  }

  // A path is useful iff no earlier arm or union of sibling arms covers it.
  bool insert(std::span<const Choice> path) {
    if (complete_) return false;
    if (path.empty()) {
      complete_ = true;
      return true;
    }

    const auto [index, alternatives] = path.front();
    auto& child = children_[index];
    if (!child) child = std::make_unique<MatchCoverage>();
    if (!child->insert(path.subspan(1))) return false;
    if (child->complete()) complete_ = ++completed_children_ == alternatives;
    return true;
  }

  bool complete() const { return complete_; }

  const MatchCoverage* child(std::size_t index) const {
    const auto it = children_.find(index);
    return it == children_.end() ? nullptr : it->second.get();
  }

private:
  std::unordered_map<std::size_t, std::unique_ptr<MatchCoverage>> children_;
  std::size_t completed_children_ = 0;
  bool complete_ = false;
};

} // namespace nebula::frontend
