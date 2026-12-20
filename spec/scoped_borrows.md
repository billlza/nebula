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
- Do not return the closure, copy it to another variable, replace its
  binding, store it in an aggregate or capture the closure itself. An
  inner literal may explicitly reborrow a variable from an outer one.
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
has an await site. It cannot be copied, reassigned, passed to a function,
returned, spawned, blocked on or timed out. A control-flow path may exit
without starting it. Dropping the cold handle destroys the frame and cannot
start the body. A detached operation would require a separate proof of the
lifetime of every input.

A local reference can be used for the last time in an immediately awaited
borrowed call. A read-only local alias of an owned scalar or string in
the same async frame may also survive suspension. The compiler still
rejects ordinary unbounded exclusive aliases across suspension, borrowed
record initializers that suspend and unproved external storage.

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

The existing overlap, read-only, suspension and retention diagnostics also
apply. The compiler can conservatively reject a generic return when the
declaration cannot establish that it carries no borrowed storage. This
model does not support arbitrary escaping callbacks, self-referential
containers or loans passed to independently scheduled tasks.

See [cross-package calls](../tests/fixtures/scoped/app/src/main.nb),
[disjoint pending calls](../tests/fixtures/async_sibling.nb),
[callback rejection](../tests/fixtures/bad_callback_relay.nb),
[branch and loop checks](../tests/fixtures/async_twice.nb) and
[frame destruction tests](../tests/cpp/runtime_lifetimes_test.cpp).
