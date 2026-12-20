#pragma once

#include <bit>
#include <cstddef>
#include <cstdint>
#include <vector>

namespace nebula::passes::detail {

// Dependencies never cross function boundaries. Most functions fit in
// one word, so copying a dependency usually needs no heap allocation.
class ParamDependencies {
  using Word = std::uint64_t;
  static constexpr std::size_t width = 64;
  Word first = 0;
  std::vector<Word> remaining;

public:
  explicit ParamDependencies(std::size_t n) : remaining(n == 0 ? 0 : (n - 1) / width) {}

  void set(std::size_t i) {
    auto& word = i < width ? first : remaining.at(i / width - 1);
    word |= Word{1} << (i % width);
  }

  bool join(const ParamDependencies& other) {
    bool changed = (other.first & ~first) != 0;
    first |= other.first;
    for (std::size_t i = 0; i < remaining.size(); ++i) {
      const auto incoming = other.remaining.at(i);
      if ((incoming & ~remaining[i]) != 0) changed = true;
      remaining[i] |= incoming;
    }
    return changed;
  }

  template <typename Visit>
  void for_each(const Visit& visit) const {
    const auto emit = [&](Word bits, std::size_t offset) {
      while (bits) {
        visit(offset + static_cast<std::size_t>(std::countr_zero(bits)));
        bits &= bits - 1;
      }
    };
    emit(first, 0);
    for (std::size_t i = 0; i < remaining.size(); ++i) emit(remaining[i], (i + 1) * width);
  }
};

} // namespace nebula::passes::detail
