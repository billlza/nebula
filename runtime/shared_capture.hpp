#pragma once

#include <atomic>
#include <memory>
#include <stdexcept>
#include <utility>

namespace nebula::rt {

// One cell per explicitly shared binding. The original value remains
// outside the cell. Only copies of this callable share the new storage.
template <class T>
struct SharedCapture {
  T value;
  std::atomic_flag active{};
  explicit SharedCapture(const T& source) : value(source) {}
};

template <class T>
auto make_capture(const T& source) {
  return std::make_shared<SharedCapture<T>>(source);
}

// A recursive call through an alias must not acquire a second mutable
// loan. Keep the cell alive even if the callback replaces its last owner.
template <class T>
class CaptureBorrow {
  std::shared_ptr<SharedCapture<T>> cell_;

public:
  explicit CaptureBorrow(std::shared_ptr<SharedCapture<T>> cell) : cell_(std::move(cell)) {
    if (cell_->active.test_and_set(std::memory_order_acquire))
      throw std::logic_error("overlapping invocation of a shared capture");
  }
  CaptureBorrow(const CaptureBorrow&) = delete;
  CaptureBorrow& operator=(const CaptureBorrow&) = delete;
  ~CaptureBorrow() { cell_->active.clear(std::memory_order_release); }
  T& get() const noexcept { return cell_->value; }
};

template <class T>
auto borrow_capture(std::shared_ptr<SharedCapture<T>> cell) {
  return CaptureBorrow<T>(std::move(cell));
}

} // namespace nebula::rt
