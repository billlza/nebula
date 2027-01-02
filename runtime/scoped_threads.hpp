#pragma once

#include <coroutine>
#include <exception>
#include <optional>
#include <thread>
#include <type_traits>
#include <utility>
#include <variant>

namespace nebula::rt {

struct ScopedJoinFailure : std::exception {
  std::exception_ptr left, right;
  ScopedJoinFailure(std::exception_ptr a, std::exception_ptr b) noexcept
      : left(std::move(a)), right(std::move(b)) {}
  const char* what() const noexcept override { return "both scoped tasks failed"; }
};

// Only the worker writes left_failure. Joining it synchronizes both
// the exception and all writes to borrowed data before the caller reads.
template <class Side, class Result>
auto run_thread_pair(Side side, Result result) {
  using T = std::invoke_result_t<Result&>;
  std::optional<std::conditional_t<std::is_void_v<T>, std::monostate, T>> value;
  std::exception_ptr left_failure, right_failure;
  std::thread worker([&] {
    try {
      side();
    } catch (...) {
      left_failure = std::current_exception();
    }
  });
  try {
    if constexpr (std::is_void_v<T>)
      result();
    else
      value.emplace(result());
  } catch (...) {
    right_failure = std::current_exception();
  }
  worker.join();
  if (left_failure && right_failure)
    throw ScopedJoinFailure(std::move(left_failure), std::move(right_failure));
  if (left_failure) std::rethrow_exception(left_failure);
  if (right_failure) std::rethrow_exception(right_failure);
  if constexpr (!std::is_void_v<T>) return std::move(value).value();
}

template <class T> class Future;
template <class T> decltype(auto) block_on(Future<T> future);

// Keep the first value in the parent frame until run_thread_pair has
// joined the worker. A failed child cannot expose a partial pair.
template <class A, class B>
Future<std::pair<A, B>> join_pair(Future<A> first, Future<B> second) {
  std::optional<A> left;
  auto right = run_thread_pair([&] { left.emplace(block_on(std::move(first))); },
                               [&] { return block_on(std::move(second)); });
  co_return std::pair<A, B>{std::move(left).value(), std::move(right)};
}

} // namespace nebula::rt
