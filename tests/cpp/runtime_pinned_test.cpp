#include "runtime/nebula_runtime.hpp"

#include <cstdint>
#include <cstdio>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string_view>
#include <type_traits>
#include <utility>
#include <vector>

namespace {
using namespace nebula::rt;

// Observe addresses at the actual T copy and assignment boundaries. No
// test-only accessor, address token or pointer escape is needed in the API.
struct Sample {
  int value;
  const Sample *copied_from = nullptr;
  const Sample *updated_at = nullptr;

  explicit Sample(int n) : value(n) {}
  Sample(const Sample &other)
      : value(other.value), copied_from(std::addressof(other)), updated_at(other.updated_at) {}
  Sample(Sample &&) = default;
  Sample &operator=(Sample &&other) noexcept {
    value = other.value;
    updated_at = this;
    return *this;
  }
};

using Owner = Pinned<Sample>;
static_assert(!std::is_default_constructible_v<Owner>);
static_assert(!std::is_constructible_v<Owner, Sample *>);
static_assert(std::is_nothrow_move_constructible_v<Owner>);
static_assert(std::is_nothrow_move_assignable_v<Owner>);
static_assert(std::is_same_v<decltype(pin_read(std::declval<const Owner &>())), Sample>);

Owner relay(Owner owner) { return owner; }

bool stable_addresses() {
  Vec<Sample> input;
  for (int i = 0; i < 17; ++i)
    vec_push(input, Sample(i));
  auto result = pin_at(input, 9);
  if (!result_is_ok(result))
    return false;
  const auto first = pin_read(result_ok_ref(result));
  const auto *slot = first.copied_from;
  if (first.value != 9 || slot == nullptr || slot == std::addressof(input.data[9]))
    return false;
  input.data.clear();
  input.data.shrink_to_fit();

  auto owner = relay(result_ok_move(result));
  if (pin_read(owner).copied_from != slot)
    return false;
  pin_write(owner, Sample(42));
  auto after = pin_read(owner);
  if (after.value != 42 || after.copied_from != slot || after.updated_at != slot)
    return false;

  Owner copy = owner;
  pin_write(copy, Sample(7));
  const auto separate = pin_read(copy);
  if (separate.copied_from == slot || separate.updated_at != separate.copied_from ||
      separate.value != 7 || pin_read(owner).value != 42)
    return false;
  std::vector<Owner> relocated;
  relocated.push_back(std::move(owner));
  for (int i = 0; i < 100; ++i)
    relocated.push_back(copy);
  if (pin_read(relocated.front()).copied_from != slot)
    return false;
  copy = std::move(relocated.front());
  const auto moved = pin_read(copy);
  if (moved.copied_from != slot || moved.updated_at != slot || moved.value != 42)
    return false;
  if (!result_is_ok(pin_select(copy, 0)))
    return false;
  auto other = pin_read(copy);
  if (other.copied_from == slot || other.value != 0)
    return false;
  if (!result_is_ok(pin_select(copy, 9)))
    return false;
  return pin_read(copy).copied_from == slot && pin_read(copy).value == 42;
}

template <class Action> bool rejects_moved(Action action) {
  try {
    action();
  } catch (const std::logic_error &error) {
    return std::string_view(error.what()) == "use of a moved pinned owner";
  }
  return false;
}

bool moved_from() {
  Vec<bool> input{{true, false}};
  auto result = pin_at(input, 1);
  auto &empty = result_ok_ref(result);
  auto valid = std::move(empty);
  if (!rejects_moved([&] { (void)pin_read(empty); }) ||
      !rejects_moved([&] { pin_write(empty, true); }) ||
      !rejects_moved([&] { (void)pin_select(empty, 0); }) || !rejects_moved([&] { valid = empty; }))
    return false;
  empty = valid;
  pin_write(empty, true);
  return pin_read(empty) && !pin_read(valid);
}

bool bounds() {
  using Index = std::int64_t;
  Vec<bool> bits;
  if (!result_is_err(pin_at(bits, 0)))
    return false;
  vec_push(bits, true);
  vec_push(bits, false);
  auto result = pin_at(bits, 0);
  auto &owner = result_ok_ref(result);
  for (const auto index : {std::numeric_limits<Index>::min(), Index{-1}, Index{2}, Index{1} << 32,
                           std::numeric_limits<Index>::max()}) {
    if (!result_is_err(pin_at(bits, index)) || !result_is_err(pin_select(owner, index)) ||
        !pin_read(owner))
      return false;
  }
  return result_is_ok(pin_select(owner, 1)) && !pin_read(owner);
}

} // namespace

int main() {
  if (!stable_addresses()) {
    std::fputs("pinned address changed or copy shared a slot\n", stderr);
    return 1;
  }
  if (!moved_from()) {
    std::fputs("moved-from owner allowed invalid access or failed reassignment\n", stderr);
    return 1;
  }
  if (!bounds()) {
    std::fputs("invalid selection changed the pinned owner\n", stderr);
    return 1;
  }
  return 0;
}
