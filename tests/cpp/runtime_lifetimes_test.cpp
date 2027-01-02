#include "runtime/nebula_runtime.hpp"

#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <mutex>
#include <stdexcept>
#include <thread>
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

// A serialized implementation cannot satisfy this rendezvous. Bound
// the wait so a regression fails instead of hanging the test process.
struct Rendezvous {
  std::mutex mutex;
  std::condition_variable changed;
  unsigned arrived = 0;
  std::thread::id first;
  nebula::rt::Scheduler* scheduler = nullptr;
  bool independent = false;

  bool meet() {
    std::unique_lock guard(mutex);
    if (++arrived == 1) {
      first = std::this_thread::get_id();
      scheduler = &current_scheduler();
      return changed.wait_for(guard, std::chrono::seconds(10), [&] { return arrived == 2; }) && independent;
    }
    independent = first != std::this_thread::get_id() && scheduler != &current_scheduler();
    changed.notify_one();
    return independent;
  }
};

Future<void> worker(Rendezvous& rendezvous, int& output, bool fail) {
  co_await YieldAwaitable{};
  if (rendezvous.meet()) output = 21;
  co_await YieldAwaitable{};
  if (fail) throw ChildFailure{};
}

Future<int> result_worker(Rendezvous& rendezvous, int& output, bool fail) {
  co_await worker(rendezvous, output, fail);
  co_return output;
}

// Return a move-only value to catch accidental copies in the join frame.
Future<std::unique_ptr<int>> owned_worker(Rendezvous& rendezvous, int& output, bool fail) {
  co_await worker(rendezvous, output, fail);
  co_return std::make_unique<int>(output + 1);
}

Future<bool> threaded(bool left, bool right, bool both_values = false) {
  Rendezvous rendezvous;
  const auto* parent = &current_scheduler();
  const auto thread = std::this_thread::get_id();
  int a = 0, b = 0;
  bool correct = false;
  try {
    if (both_values) {
      auto pair = co_await nebula::rt::join_pair(owned_worker(rendezvous, a, left),
                                                  result_worker(rendezvous, b, right));
      correct = !left && !right && pair.first && *pair.first == 22 && pair.second == 21;
    } else {
      auto n = co_await nebula::rt::join_threaded(worker(rendezvous, a, left),
                                                  result_worker(rendezvous, b, right));
      correct = !left && !right && a + n == 42;
    }
  } catch (const ChildFailure&) {
    correct = left != right;
  } catch (const nebula::rt::ScopedJoinFailure& both) {
    correct = left && right && both.left && both.right && both.left != both.right;
  }
  co_return correct && a == 21 && b == 21 && parent == &current_scheduler() &&
            thread == std::this_thread::get_id();
}

bool capture_lifetime() {
  using nebula::rt::borrow_capture;
  auto cell = nebula::rt::make_capture(40);
  auto other = cell;
  std::weak_ptr weak(cell);
  bool rejected = false;
  try {
    auto loan = borrow_capture(cell);
    ++loan.get();
    auto nested = borrow_capture(other);
    ++nested.get();
  } catch (const std::logic_error&) {
    rejected = true;
  }
  {
    auto recovered = borrow_capture(other);
    cell.reset();
    other.reset();
    if (weak.expired() || ++recovered.get() != 42) return false;
  }
  return rejected && weak.expired();
}

using Cell = std::shared_ptr<nebula::rt::SharedCapture<int>>;

Future<int> suspend_with_loan(Cell cell, bool fail) {
  auto guard = nebula::rt::borrow_capture(std::move(cell));
  co_await YieldAwaitable{};
  if (fail) throw ChildFailure{};
  co_return ++guard.get();
}

Future<bool> shared_invocation() {
  auto cell = nebula::rt::make_capture(40);
  auto task = nebula::rt::spawn(suspend_with_loan(cell, false));
  co_await YieldAwaitable{};
  bool conflict = false;
  try {
    auto nested = nebula::rt::borrow_capture(cell);
    ++nested.get();
  } catch (const std::logic_error&) {
    conflict = true;
  }
  if (co_await task != 41 || !conflict) co_return false;
  try {
    co_await suspend_with_loan(cell, true);
    co_return false;
  } catch (const ChildFailure&) {
    // The throwing frame must release the guard before the next call.
    if (cell.use_count() != 1) co_return false;
  }
  co_return co_await suspend_with_loan(std::move(cell), false) == 42;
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
  check("native thread rendezvous", block_on(threaded(false, false)));
  check("worker failure", block_on(threaded(true, false)));
  check("result failure", block_on(threaded(false, true)));
  check("paired thread exceptions", block_on(threaded(true, true)));
  check("ordered worker values", block_on(threaded(false, false, true)));
  check("failed first value", block_on(threaded(true, false, true)));
  check("failed second value", block_on(threaded(false, true, true)));
  check("both values failed", block_on(threaded(true, true, true)));
  check("shared capture reentry and release", capture_lifetime());
  check("suspended shared invocation", block_on(shared_invocation()));
  check("interrupted scheduler and pending child", restored(false));
  check("interrupted scheduler and pending pair", restored(true));
  return failures == 0 ? 0 : 1;
}
