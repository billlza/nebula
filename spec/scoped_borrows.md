# Scoped captures and asynchronous loans

These are experimental hosted compiler features. A local closure may
borrow an enclosing binding. An async call may borrow arguments for the
duration of one future. Neither feature adds a stable closure layout, a
cross-thread borrowing protocol or a native reference ABI.

## Capture a binding

```nebula
fn apply(f: Fn(Int) -> Int, amount: Int) -> Int { return f(amount) }

fn main() -> Void {
  let total = 20
  let factor = 2
  let add = fn[ref total, ref shared factor](x: Int) -> Int {
    total = total + factor * x
    return total
  }
  expect_eq(apply(add, 11), 42)
  expect_eq(total, 42)
}
```

- `ref total` borrows the original variable exclusively. `ref shared factor`
  permits other readers. The rest of the free variables use the usual
  [snapshot rules](closures.md). A capture list names only loans.
- A listed name must resolve to a free binding in the literal. Duplicate
  names, shadowed or unused entries, callable handles and asynchronous
  resources are rejected. Use a local `let ref` or `let ref shared` for
  a specific field and borrow that binding for independent field access.
- Bind the literal to a local with `let`. It can be called repeatedly
  within its scope. The last reachable call ends its loans on each path.
  A later iteration may extend them over a loop edge. A local alias cannot
  convert a shared source to exclusive access.
- A synchronous factory can [return a checked loan](#return-a-borrowing-closure).
  Other copies, reassignment, aggregate storage and capturing a borrowed
  closure are rejected. An inner literal may explicitly reborrow a
  variable from an outer one.
- A synchronous function may receive this closure in a by-value `Fn`
  parameter when the compiler proves that every use invokes it directly
  or forwards it to another such parameter. The proof follows qualified
  function identities across loaded modules. External, asynchronous,
  annotated and unresolved targets, copies and cycles with no proof
  cannot receive a borrowed callback. A borrowing async closure must
  always be invoked through its own local name.

The hosted backend emits a local lambda with references for the selected
bindings. A direct local call does not allocate a type-erased closure
wrapper. Crossing a verified `Fn` parameter may still create such a wrapper.

## Return a borrowing closure

```nebula
fn counter<'a>(ref 'a n: Int, step: Int) -> Fn<'a>() -> Int {
  return fn[ref n]() -> Int { n = n + step return n }
}

fn main() -> Void {
  let n = 38
  let advance = counter(n, 2)
  expect_eq(advance(), 40)
  expect_eq(advance(), 42)
  expect_eq(n, 42)
}
```

The environment carries an exclusive loan of `n` and an owned copy of
`step`. The caller may access `n` again after the final call. For read-only
access, use `ref shared` in both the input and the capture. A mutable input
reserves exclusive access at the caller even if the literal only reads it.

A named, synchronous function may return a literal, its local binding, or
another factory's checked result. The compiler follows reborrows to their
original places and checks each capture against the named input lifetimes
and [outlives relations](lifetimes.md). A local wrapper cannot escape by
reference. A reference to one of its externally borrowed fields can.
The example [in a package](../tests/fixtures/returned_loans/app/src/main.nb)
also uses a [self reference](self_references.md).

`Fn<'x, 'y>(Int) -> Int` protects the union of the declared sources. A
branch may use only a subset. Callers must keep every candidate live.
Use a field argument to restrict a loan to that part of an object.
The lifetime list is valid only on a function result. Bind the returned
value before calling it or passing it to a verified callback parameter.
Erasing it into a plain return type, an async closure or a future is
unsupported. Returning the environment can allocate a callable wrapper.

## Borrow for one future

```nebula
module main
import std::task

async fn increment<'a>(ref 'a n: Int) -> Int {
  let ref item = n
  await yield_now()
  item = item + 1
  return item
}

async fn main() -> Void {
  let n = 41
  let pending = increment(n)
  await yield_now()
  expect_eq(await pending, 42)
  expect_eq(n, 42)
}
```

The future is cold. Its arguments are bound at creation and its body
starts when awaited. Here `n` cannot be read or written between
`increment(n)` and `await pending`. A shared input allows reads over
the same interval. A field projection protects the overlapping portion of
the source. A reborrow rooted in a named async parameter remains bounded
by that invocation.

A named async function must declare each borrowed input lifetime,
including the channels of a [borrowed record](lifetimes.md#borrowed-records).
Its result must be owned. The ordinary rules for named lifetime contracts
exclude externs, public adapters, constrained signatures and erased function
values. An async literal uses the same explicit capture syntax as a
synchronous literal. Its ordinary parameters must be owned.

```nebula
module main
import std::task

async fn main() -> Void {
  let count = 40
  let step = 2
  let advance = async fn[ref count, ref shared step]() {
    await yield_now()
    count = count + step
  }
  await advance()
  expect_eq(count, 42)
}
```

Invoking a borrowing async closure reserves its captured storage for the
future. Two pending invocations may share read-only captures. An exclusive
capture prevents another invocation while the previous loan is live.
Each invocation still copies unlisted snapshots into its own frame.

A borrowed future must be awaited directly or assigned to a local that
has an await site. A directly awaited `join_scoped` can consume two such
locals, as can a [threaded join](#borrow-across-a-native-thread) with
additional transfer checks. Copying, reassignment, ordinary argument passing, returning,
spawning, blocking on the future and applying a timeout are rejected. A control-flow path may exit
without starting it. Dropping the cold handle destroys the frame and cannot
start the body. A detached operation would require a separate proof of the
lifetime of every input.

A local reference can be used for the last time in an immediately awaited
borrowed call. A read-only local alias of an owned scalar or string in
the same async frame may also survive suspension. The compiler still
rejects ordinary unbounded exclusive aliases across suspension, borrowed
record initializers that suspend and unproved external storage.

## Schedule two children

```nebula
module main
import std::task

async fn bump<'a>(ref 'a x: Int) { await yield_now() x = x + 1 }

async fn main() -> Void {
  let x = 20
  let y = 20
  let p = bump(x)
  let q = bump(y)
  await join_scoped(p, q)
  expect_eq(x + y, 42)
}
```

`await join_scoped(side, result)` consumes two named futures of types
`Future<Void>` and `Future<T>`. It yields the second child's value, which
may also be `Void`. The handles must be distinct. Both sets of loans
stay live until the join. The children can read the same shared source
or exclusively borrow disjoint fields. Neither can write a field borrowed
by the other. The parent cannot store, detach or time out the join.

The hosted scheduler queues the children independently on the same thread.
An operation waiting for I/O stays suspended until its original wakeup.
Both children finish before the join returns or propagates an exception.
If both throw, the hosted runtime retains both exception pointers in
`ScopedJoinFailure`. A nonterminating child can keep the join suspended.
These guarantees apply to exceptions and ordinary completion. A fatal
runtime panic aborts the process. No cross-thread loan, cancellation or
execution order is promised.

## Borrow across a native thread

The hosted runtime provides experimental `await join_threaded(side, result)`.
Both arguments must be distinct local futures with explicit scoped loans.
Each child starts once, and the result comes from the second child.

```nebula
module main
import std::task

async fn bump<'a>(ref 'a n: Int) { await yield_now() n += 1 }

async fn main() {
  let x = 41
  let y = 41
  let left = bump(x)
  let right = bump(y)
  await join_threaded(left, right)
  expect_eq(x + y, 84)
}
```

When both children return values, use `let pair = await join_pair(a, b)`.
It returns `Joined<A, B>` with the first child's value in `pair.first` and
the second child's value in `pair.second`, independent of completion order.
Each result must be owned, non-`Void` and transferable. Both futures must
be named, distinct, directly awaited by the join and scoped to live inputs.
The worker and alias checks are shared with `join_threaded`. A returned
`Err` remains an ordinary value, so the caller can inspect the other result.
If a child throws, the parent receives the exception after both finish and
no partial pair is returned. See the [mixed results test](../tests/fixtures/pair/values.nb).

The first child runs on a new native thread and the second runs on the
calling thread. Each has its own scheduler. The parent scheduler pauses
until both children finish. Joining synchronizes the worker's writes and
exception with the caller. A failed second child still waits for the
worker, and `ScopedJoinFailure` retains both failures if both children
throw. Thread creation failure propagates without starting either child.
A child that never completes prevents the join from returning. Prefer
`join_scoped` for cooperative work that needs the parent scheduler.

The checker follows each future to its original async function or known
borrowing literal. Its reachable direct calls must be available for
inspection. Scalars, strings and plain records of transferable data are
supported, including concrete arguments to generic workers. Independent
fields may be written concurrently. Shared read access to one location
is allowed. Overlapping writes through different handles are rejected.
The [native tests](../tests/cpp/runtime_lifetimes_test.cpp) require both
threads to reach a bounded rendezvous with different thread identities
and schedulers.

For [vectors](vectors.md), workers may share a concrete `Vec<Int>`,
`Vec<Bool>`, `Vec<Float>` or `Vec<String>` through `ref shared`. The supported
queries are `len`, `is_empty`, `get_or` and `at`. A helper receiving the vector
must declare the same concrete shared parameter. An owned
`Result<T, String>` with a scalar or string success value can cross the join.
The [range example](../examples/parallel_range/README.md) checks every read.

The subset excludes untracked futures, nested worker creation,
native and indirect calls, callable fields, pinned storage, opaque
resources, other enums, and closures with shared cells or unresolved generic
environments. `yield_now` can suspend a worker. Direct calls to the
[read-only text queries](../examples/parallel_text/README.md) in `std::text`
are also supported. Each borrows one string for the duration of the call
and returns an integer. The same worker restriction applies to all other
native calls, including identically named externs with no-escape annotations.
A join cannot escape through a return, a stored future, a timeout
or a detached task.

## Consuming a handle

Awaiting a named `Future` or `Task`, or transferring it by value, consumes
that handle. The compiler tracks uses and fresh definitions in the control
flow graph. Mutually exclusive branches may each wait once. A loop that
waits twice without creating a fresh handle is rejected. Independent
record fields are tracked separately. An assignment to one field does not
reset its siblings. Consuming a handle through borrowed storage is rejected.
Analysis of shared and region-backed handles uses the allocation identities
available to [storage analysis](lifetimes.md#analysis).

The runtime owns a child coroutine through its awaiter. If result extraction
throws or the waiting frame is unwound, destruction releases the child.
A spawned task is owned by the scheduler while it can resume. Dropping the
user handle keeps that task active until completion or scheduler shutdown.
The scheduler queues completed frames for release after the current resume
returns. Timeout returns control to the caller while the unfinished owned
task remains scheduled. The runtime does not promise cancellation of its
side effects.

## Checks and limits

| Code | Meaning |
| --- | --- |
| NBL-T185 | Invalid explicit capture |
| NBL-T186 | Borrowing closure escapes or loses its checked call target |
| NBL-T187 | Borrowed future escapes, is ignored or has no await site |
| NBL-T188 | A path may await a borrowed future twice |
| NBL-T189 | An async handle is already consumed or cannot be moved from borrowed storage |
| NBL-T250 | Unsupported or unproven borrowing closure result |
| NBL-T251 | Capture has no root in an eligible input |
| NBL-T252 | Generic result lacks a value ownership proof at this call |
| NBL-T253 | Scoped join requires two named handles and a direct await |
| NBL-T262 | Threaded join lacks a known scoped future |
| NBL-T263 | A worker argument, capture, result or reachable call is not proven transferable |
| NBL-T274 | A field of the joined result lacks an owned non-Void value |

The existing overlap, read-only, suspension and retention diagnostics also
apply. [Owned captures](closures.md#owned-captures) can be stored when no
external loans remain. [Generic return checks](lifetimes.md#generic-value-results) run
through intermediate wrappers. Arbitrarily stored loans, raw interior pointers and detached tasks
borrowing a parent remain outside this model.

See [cross-package calls](../tests/fixtures/scoped/app/src/main.nb),
[disjoint pending calls](../tests/fixtures/async_sibling.nb),
[callback rejection](../tests/fixtures/bad_callback_relay.nb),
[branch and loop checks](../tests/fixtures/async_twice.nb) and
[frame destruction tests](../tests/cpp/runtime_lifetimes_test.cpp).
