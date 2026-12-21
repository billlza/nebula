#include "runtime/nebula_runtime.hpp"

#include <cstdio>
#include <memory>
#include <utility>
#include <vector>

namespace {
using nebula::rt::block_on;
using nebula::rt::current_scheduler;
using nebula::rt::Future;
using nebula::rt::YieldAwaitable;

struct ChildFailure {};

template <class T> Future<T> failed(std::shared_ptr<int> owner) {
  co_await YieldAwaitable{};
  ++*owner;
  throw ChildFailure{};
}

template <class T> Future<bool> catch_child() {
  auto owner = std::make_shared<int>(0);
  try {
    co_await failed<T>(owner);
  } catch (const ChildFailure &) {
    co_return *owner == 1 && owner.use_count() == 1;
  }
  co_return false;
}

Future<void> suspended(std::shared_ptr<int> owner) {
  co_await YieldAwaitable{};
  ++*owner;
}

Future<bool> dropped_task() {
  auto owner = std::make_shared<int>(0);
  // Drop the last user handle before the first scheduler tick. The child
  // must stay alive while the scheduler still has its continuation queued.
  (void)nebula::rt::spawn(suspended(owner));
  co_await YieldAwaitable{};
  if (owner.use_count() != 2)
    co_return false;
  co_await YieldAwaitable{};
  co_return *owner == 1 && owner.use_count() == 1;
}

Future<bool> joined_tasks() {
  auto owner = std::make_shared<int>(0);
  std::vector<nebula::rt::Task<void>> tasks;
  for (int i = 0; i < 128; ++i)
    tasks.push_back(nebula::rt::spawn(suspended(owner)));
  for (auto &task : tasks)
    co_await task;
  co_return *owner == 128 && owner.use_count() == 1;
}

// Both children must run before either finishes. Give the result
// child a second suspension to exercise attaching to an active frame.
Future<void> side_work(std::vector<int>& trace, bool fail) {
  trace.push_back(1);
  co_await YieldAwaitable{};
  trace.push_back(3);
  if (fail) throw ChildFailure{};
}

Future<int> result_work(std::vector<int>& trace, bool fail) {
  trace.push_back(0);
  co_await YieldAwaitable{};
  trace.push_back(2);
  co_await YieldAwaitable{};
  co_await YieldAwaitable{};
  trace.push_back(4);
  if (fail) throw ChildFailure{};
  co_return 42;
}

Future<bool> paired(bool left, bool right) {
  std::vector<int> trace;
  bool correct = false;
  try {
    const auto n = co_await nebula::rt::join_scoped(side_work(trace, left), result_work(trace, right));
    correct = !left && !right && n == 42;
  } catch (const ChildFailure&) {
    correct = left != right;
  } catch (const nebula::rt::ScopedJoinFailure& both) {
    correct = left && right && both.left && both.right && both.left != both.right;
  }
  const std::vector<int> expected{0, 1, 2, 3, 4};
  co_return correct && trace == expected;
}

Future<void> interrupted(std::shared_ptr<int> owner) {
  current_scheduler().schedule_action([] { throw ChildFailure{}; });
  co_await suspended(std::move(owner));
}

bool restored(bool pair) {
  auto owner = std::make_shared<int>(0);
  const auto *previous = nebula::rt::g_current_scheduler;
  try {
    if (pair)
      block_on(nebula::rt::join_scoped(suspended(owner), interrupted(owner)));
    else
      block_on(interrupted(owner));
  } catch (const ChildFailure &) {
    return nebula::rt::g_current_scheduler == previous && owner.use_count() == 1;
  }
  return false;
}
} // namespace

int main() {
  int failures = 0;
  const auto check = [&](const char *name, bool passed) {
    if (!passed) {
      std::fprintf(stderr, "lifetime check failed: %s\n", name);
      ++failures;
    }
  };
  check("failed child returning a value", block_on(catch_child<int>()));
  check("failed child returning void", block_on(catch_child<void>()));
  check("unobserved task", block_on(dropped_task()));
  check("joined tasks", block_on(joined_tasks()));
  check("independently scheduled pair", block_on(paired(false, false)));
  check("failed side waits for result", block_on(paired(true, false)));
  check("failed result waits for side", block_on(paired(false, true)));
  check("both exceptions preserved", block_on(paired(true, true)));
  check("interrupted scheduler and pending child", restored(false));
  check("interrupted scheduler and pending pair", restored(true));
  return failures == 0 ? 0 : 1;
}
