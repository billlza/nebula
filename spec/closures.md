# Closures and callback types

A function literal creates a callable value. Declare parameter
types explicitly. An omitted result type means `Void`.

```nebula
fn counter(start: Int) -> Fn() -> Int {
  return fn() -> Int {
    start = start + 1
    return start
  }
}

fn main() -> Void {
  let next = counter(39)
  expect_eq(next(), 40)
  let copy = next
  expect_eq(next(), 41)
  expect_eq(next(), 42)
  expect_eq(copy(), 41)
}
```

## Capture and invocation

- By default a literal copies the current value of each referenced outer local
  or value parameter. It reads the whole binding, including when only one field
  is used. A synchronous body runs on invocation. Writes to a capture persist in that
  callable's private environment. Ordinary value copies get independent state.
- A nested literal takes its snapshot when the inner literal is evaluated.
  Capture uses binding identity, so shadowing a name creates a distinct local.
  Named functions and other module symbols do not need an environment slot.
- The body starts a fresh return, loop, borrow and unsafe context. An enclosing
  unsafe block cannot authorize an unsafe call inside a literal.
- An outer `ref` parameter requires an [explicit capture loan](scoped_borrows.md).
  A synchronous literal can accept its own
  mutable reference. For example, `fn(ref n: Int) { n = n + amount }` has type
  `Fn(ref Int) -> Void`. Calls use the usual exclusive borrow rules. A known
  target uses that body's escape summary, including any external call that
  may retain the reference. After mutable replacement the target is unknown.
- Closure creation participates in [region escape analysis](region_model.md).
  Returning a closure containing a region allocation may promote that allocation
  and report `NBL-R001`. Strict mode rejects this escape.
- Snapshot captures must be copyable. The checker conservatively rejects tasks and
  futures in a captured type, its type arguments or its declared fields and
  payloads. This requirement propagates through forwarded generic parameters.

## Asynchronous closures

An `async fn` literal returns a future when called. The result type written
after the arrow describes the eventual value. For example, this factory
returns a callable of type `Fn(Int) -> Future<Int>`.

```nebula
module main
import std::task

fn make(base: Int) -> Fn(Int) -> Future<Int> {
  return async fn(n: Int) -> Int {
    await yield_now()
    return base + n
  }
}

async fn main() -> Void {
  let f = make(40)
  let pending = f(2)
  f = make(0)
  expect_eq(await pending, 42)
}
```

There are two copies to consider. Creating the callable snapshots its
captures. Calling it passes owned values to a separate coroutine frame
before the initial suspension. A pending future survives replacement or
destruction of the callable. Writes to a capture affect only that invocation.
A later invocation starts from the stored snapshot.

An unrestricted async function or literal rejects `ref` parameters with
`NBL-T134`. Its future may start after the caller has returned. A
[named async contract](scoped_borrows.md#borrow-for-one-future) binds
explicit input lifetimes to a local await. A literal can use
`async fn[ref total, ref shared step]()` to borrow its environment under
the same scope restrictions. Capturing a task handle remains invalid.

`RUN-160` through `RUN-162` exercise delayed invocation, replacement, nested
literals, task joining, generic captures and error propagation. `CHK-300`
through `CHK-302` cover unsafe contexts, missing returns and forbidden borrows.

## Representation and scope

The front end lifts each body into a function. Source arguments come first.
Trailing parameters access the synchronous callable's private storage
by reference or provide owned snapshots for an async invocation. NIR records the
creation and captured operands separately from a call. Static interface
specialization also substitutes type names in nested literal signatures.

In the hosted C++ backend, a program with emitted closures stores callable
values in `std::function`, which may allocate. Programs without closures
keep the native function-pointer representation. The compiler rejects a
program combining closures with a native `extern fn` signature that includes
a callable, including through an aggregate. This prevents changing a native
callback's ABI silently.

A [borrowing literal](scoped_borrows.md) binds selected variables by
reference in a local lambda and keeps its other captures private.
A named factory can [return that environment](scoped_borrows.md#return-a-borrowing-closure)
with an explicit lifetime list on the result, such as `Fn<'a>() -> Int`.
Anonymous generic parameters and direct invocation of a literal expression
remain unavailable.
Bind the callable to a name before calling it. No new freestanding, C ABI
or installed-release support is implied.

## Diagnostics

| Code | Rejected operation |
| --- | --- |
| NBL-T140 | A literal outside a function body |
| NBL-T141 | Implicit capture of a reference parameter |
| NBL-T142 | Copying a task or future into a closure |
| NBL-T143 | Native callback ABI mixed with emitted closures |

`RUN-140` through `RUN-143` exercise value snapshots, mutation, nested
literals, generic forwarding, region promotion and a [combined example](../tests/fixtures/closure_combined.nb)
using interface constraints and nested patterns. `CHK-270` through `CHK-279`
cover unsafe and missing returns, borrow conflicts, callback replacement,
resource capture, native ABI protection and strict region rejection.

[`RUN-144`](../tests/cases/run/RUN-144-closure-selection-packages/case.toml)
builds a [two-package example](../tests/fixtures/selection). The library
provides a generic filter and map operation. The application implements
the ranking interface and checks accepted, filtered and failed conversions.
