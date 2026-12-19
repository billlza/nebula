#pragma once

#include <optional>
#include <string>
#include <string_view>

namespace nebula::frontend {

// Each phase checks its own binding identity before comparing paths. A missing
// field denotes the entire binding. Dots separate components, so a.b overlaps
// a.b.c but not a.bc.
struct BorrowPath {
  std::string base;
  std::optional<std::string> field;

  [[nodiscard]] bool overlaps(const BorrowPath& other) const {
    if (!field || !other.field) return true;
    std::string_view shorter = *field;
    std::string_view longer = *other.field;
    if (shorter.size() > longer.size()) shorter.swap(longer);
    return longer.starts_with(shorter) &&
           (shorter.size() == longer.size() || longer[shorter.size()] == '.');
  }

  [[nodiscard]] std::string describe() const {
    return field ? base + "." + *field : base;
  }

  // For paths known to overlap, report the enclosing path.
  [[nodiscard]] std::string overlap_label(const BorrowPath& other) const {
    if (!field || !other.field) return base;
    return field->size() <= other.field->size() ? describe() : other.describe();
  }
};

} // namespace nebula::frontend
