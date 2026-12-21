#pragma once

#include "runtime/vec.hpp"

#include <cstddef>
#include <cstdint>
#include <memory>
#include <optional>
#include <stdexcept>
#include <type_traits>
#include <utility>
#include <vector>

namespace nebula::rt {

// Only the outer owner moves. The block never resizes its storage after
// binding the pointer. Slot also gives Bool a real object, not a packed bit.
template <class T> class Pinned {
  struct Slot {
    T value;
    explicit Slot(const T &element) : value(element) {}
  };

  struct Block {
    std::vector<Slot> slots;
    std::size_t index;
    T *selected;

    Block(const std::vector<T> &values, std::size_t position) : index(position) {
      slots.reserve(values.size());
      for (const auto &value : values)
        slots.emplace_back(value);
      selected = std::addressof(slots[index].value);
    }

    Block(const Block &other)
        : slots(other.slots), index(other.index), selected(std::addressof(slots[index].value)) {}
    Block &operator=(const Block &) = delete;
  };

  std::unique_ptr<Block> block_;

  explicit Pinned(const std::vector<T> &values, std::size_t position)
      : block_(std::make_unique<Block>(values, position)) {}

  static bool valid(std::int64_t index, std::size_t size) {
    return index >= 0 && std::cmp_less(index, size);
  }

  const Block &storage() const {
    if (!block_)
      throw std::logic_error("use of a moved pinned owner");
    return *block_;
  }

public:
  static std::optional<Pinned> at(const Vec<T> &values, std::int64_t index) {
    if (!valid(index, values.data.size()))
      return std::nullopt;
    return Pinned(values.data, static_cast<std::size_t>(index));
  }

  Pinned(Pinned &&) noexcept = default;
  Pinned &operator=(Pinned &&) noexcept = default;

  Pinned(const Pinned &other) : block_(std::make_unique<Block>(other.storage())) {}
  Pinned &operator=(const Pinned &other) {
    if (this != &other)
      block_ = std::make_unique<Block>(other.storage());
    return *this;
  }

  bool select(std::int64_t index) {
    if (!valid(index, storage().slots.size()))
      return false;
    block_->index = static_cast<std::size_t>(index);
    block_->selected = std::addressof(block_->slots[block_->index].value);
    return true;
  }

  T read() const { return *storage().selected; }
  void write(T &&value) { *storage().selected = std::move(value); }
};

template <class T> T pin_read(const Pinned<T> &owner) { return owner.read(); }

template <class T> void pin_write(Pinned<T> &owner, std::type_identity_t<T> value) {
  owner.write(std::move(value));
}

} // namespace nebula::rt
