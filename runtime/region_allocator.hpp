#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <limits>
#include <memory>
#include <new>
#include <type_traits>
#include <utility>
#include <vector>

// v0.1 runtime: bump/arena region allocator.
//
// Properties:
// - O(1) amortized allocation (no per-object malloc in the common case)
// - Frees all memory at end of scope
// - Runs non-trivial destructors in reverse allocation order
struct Region {
  struct Block {
    std::uint8_t* data = nullptr;
    std::size_t cap = 0;
    std::size_t off = 0;
  };
  struct DtorRecord {
    void* ptr = nullptr;
    void (*destroy)(void*) = nullptr;
  };

  std::vector<Block> blocks;
  std::vector<DtorRecord> dtors;
  std::size_t default_block_size = 64 * 1024; // 64KiB

  Region() = default;
  explicit Region(std::size_t block_size) : default_block_size(block_size) {}

  Region(const Region&) = delete;
  Region& operator=(const Region&) = delete;
  Region(Region&&) = default;
  Region& operator=(Region&& other) noexcept {
    if (this != &other) {
      Region retired(std::move(*this));
      blocks = std::move(other.blocks);
      dtors = std::move(other.dtors);
      default_block_size = other.default_block_size;
    }
    return *this;
  }

  void* alloc(std::size_t size, std::size_t align = alignof(std::max_align_t)) {
    if (size == 0) size = 1;
    if (align == 0) align = 1;

    constexpr auto max_block = static_cast<std::size_t>(std::numeric_limits<std::ptrdiff_t>::max());
    if ((align & (align - 1)) != 0 || align > max_block || size > max_block - (align - 1))
      throw std::bad_alloc();

    auto alloc_from = [&](Block& block) -> void* {
      auto available = block.cap - block.off;
      if (size > available) return nullptr;
      void* next = block.data + block.off;
      if (!std::align(align, size, next, available)) return nullptr;
      block.off = block.cap - (available - size);
      return next;
    };

    if (!blocks.empty()) {
      if (void* p = alloc_from(blocks.back())) return p;
    }

    const auto cap = std::max(default_block_size, size + (align - 1));
    if (cap > max_block) throw std::bad_alloc();
    std::unique_ptr<void, decltype(&std::free)> storage(std::malloc(cap), &std::free);
    if (!storage) throw std::bad_alloc();
    Block block{static_cast<std::uint8_t*>(storage.get()), cap, 0};
    void* p = alloc_from(block);
    if (!p) throw std::bad_alloc();
    // Retain ownership until the block table itself has grown successfully.
    blocks.push_back(block);
    storage.release();
    return p;
  }

  void register_dtor(void* ptr, void (*destroy)(void*)) {
    if (!ptr || !destroy) return;
    dtors.push_back(DtorRecord{ptr, destroy});
  }

  template <typename T, typename... Args>
  T* make(Args&&... args) {
    void* mem = alloc(sizeof(T), alignof(T));
    T* obj = new (mem) T(std::forward<Args>(args)...);
    if constexpr (!std::is_trivially_destructible_v<T>) {
      try {
        register_dtor(obj, [](void* p) { std::destroy_at(static_cast<T*>(p)); });
      } catch (...) {
        std::destroy_at(obj);
        throw;
      }
    }
    return obj;
  }

  ~Region() {
    for (auto it = dtors.rbegin(); it != dtors.rend(); ++it) {
      if (it->destroy) it->destroy(it->ptr);
    }
    for (auto& b : blocks) {
      std::free(b.data);
    }
  }
};

#define NEBULA_REGION(name) Region name

#define NEBULA_ALLOC(region, T, ...) (region).make<T>(__VA_ARGS__)

