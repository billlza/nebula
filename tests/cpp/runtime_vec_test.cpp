#include "runtime/vec.hpp"

#include <concepts>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <string>
#include <type_traits>
#include <utility>

namespace {
using namespace nebula::rt;
using Numbers = Vec<std::int64_t>;
template <class V>
concept CanPush = requires(V &v) { vec_push(v, 1); };
template <class V>
concept CanSet = requires(V &v) { vec_set_at(v, 0, 1); };
template <class V>
concept CanPop = requires(V &v) { vec_pop(v); };

static_assert(CanPush<Numbers> && CanSet<Numbers> && CanPop<Numbers>);
static_assert(!CanPush<const Numbers> && !CanSet<const Numbers> && !CanPop<const Numbers>);
static_assert(std::same_as<decltype(vec_at(std::declval<const Numbers &>(), 0)),
                           Result<std::int64_t, std::string>>);

using ImmediateRead = decltype(vec_try_at(std::declval<const Numbers &>(), 0));
static_assert(std::is_trivially_destructible_v<ImmediateRead>);

bool boundaries() {
  Numbers numbers;
  if (result_is_ok(vec_pop(numbers)))
    return false;
  vec_push(numbers, 0);
  for (auto index : {std::numeric_limits<std::int64_t>::min(), std::int64_t{-1}, std::int64_t{1},
                     std::numeric_limits<std::int64_t>::max()}) {
    auto read = vec_try_at(numbers, index);
    if (!result_is_err(read) || std::string(result_err_move(read)) != "vector index out of bounds")
      return false;
    if (result_is_ok(vec_at(numbers, index)) || result_is_ok(vec_set_at(numbers, index, 99)) ||
        vec_get_or(numbers, index, 42) != 42 || vec_len(numbers) != 1 ||
        result_ok_ref(vec_at(numbers, 0)) != 0)
      return false;
  }
  return result_is_ok(vec_set_at(numbers, 0, 7)) && result_ok_ref(vec_try_at(numbers, 0)) == 7 &&
         result_ok_ref(vec_pop(numbers)) == 7 && vec_is_empty(numbers);
}

bool slice_boundaries() {
  const Numbers empty;
  if (!result_is_ok(vec_slice(empty, 0, 0)) ||
      !result_is_err(vec_slice(empty, std::numeric_limits<std::int64_t>::min(), 0)) ||
      !result_is_err(vec_slice(empty, 0, std::numeric_limits<std::int64_t>::max())))
    return false;
  const Numbers source{{2, 3, 5}};
  for (std::int64_t start = -2; start <= 5; ++start) {
    for (std::int64_t end = -2; end <= 5; ++end) {
      auto result = vec_slice(source, start, end);
      const bool contained = 0 <= start && start <= end && end <= 3;
      if (result_is_ok(result) != contained)
        return false;
      if (!contained) {
        if (result_err_ref(result) != "invalid vector range")
          return false;
        continue;
      }
      const auto &window = result_ok_ref(result);
      if (vec_len(window) != end - start)
        return false;
      for (auto i = start; i < end; ++i) {
        if (result_ok_ref(vec_at(window, i - start)) != result_ok_ref(vec_at(source, i)))
          return false;
      }
    }
  }
  return true;
}

bool packed_bits() {
  Vec<bool> bits;
  for (int i = 0; i < 129; ++i)
    vec_push(bits, i == 128);
  auto slice = vec_slice(bits, 63, 129);
  auto top = vec_pop(bits);
  auto previous = vec_at(bits, 64);
  if (!result_is_ok(vec_set_at(bits, 64, true)))
    return false;
  for (int i = 0; i < 1024; ++i)
    vec_push(bits, false);
  const auto &copy = result_ok_ref(slice);
  return vec_len(copy) == 66 && !result_ok_ref(vec_at(copy, 1)) &&
         result_ok_ref(vec_at(copy, 65)) && result_ok_ref(top) && !result_ok_ref(previous) &&
         result_ok_ref(vec_at(bits, 64)) && !result_ok_ref(vec_at(bits, 63)) &&
         !result_ok_ref(vec_at(bits, 65));
}
} // namespace

int main() {
  if (!boundaries() || !slice_boundaries() || !packed_bits()) {
    std::fputs("checked vector access failed\n", stderr);
    return 1;
  }
}
