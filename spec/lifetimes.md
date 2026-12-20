# Function lifetimes and local references

The source compiler supports named lifetimes on ordinary synchronous
functions. This feature does not add a native ABI or freestanding target.

```nebula
fn choose<'a, T>(ref 'a left: T, ref 'a right: T, flag: Bool) -> ref 'a T {
  if flag { return left }
  return right
}

fn main() -> Void {
  let a = 1
  let b = 2
  let ref picked = choose(a, b, false)
  picked = 42
  expect_eq(b, 42)
}
```

## Signature and storage

Lifetime names begin with an apostrophe. Declare them before type parameters.
A named lifetime on a `ref` input requires the compiler to rule out retention
outside the call and its declared result. A returned reference may originate
in any input with the result lifetime, including a field or a reborrow of
one of those inputs. With one reference input, `-> ref Int` infers its lifetime.
With several reference inputs, name the result lifetime explicitly.

A normal `let` reads the value. A `let ref` takes an exclusive mutable loan of
a local place, a rooted field or a borrowed call result. Assignment through the
new binding changes the original storage. A local alias has a fixed target.
Returning a reference to a local value, a temporary or a parameter with a
different lifetime is an error. Returning a copied scalar from a borrowed
field does not by itself force region promotion.

Borrow contracts use direct calls. They cannot cross extern, export, async,
interface, constrained-function, annotated-function or closure boundaries.
A borrowed return cannot be converted to a plain `Fn` value. Local refs cannot
be captured or passed to callees that may retain them. A loan may end before
an `await` but cannot span a suspension or suspend during initialization.
Shared read-only loans remain outside this syntax.

## Outlives relations

In `where 'a: 'b`, the storage supplying `'a` lives at least as long as
`'b`. The direction matters. The function can use a source from `'a`
where it promises a result valid for `'b`. It cannot assume the reverse.
The checker follows relations transitively, so `'a: 'b, 'b: 'c` allows
an `'a` input to supply an `'c` result. A cycle of distinct names requires
the same validity interval. Duplicate edges and direct self-edges are errors.
An output-only name must have a path from an input. All other named
lifetimes must appear on reference inputs.

The compiler instantiates every argument for at least the call. The only
permitted channel for a longer loan is the declared result. At each call
site, the result keeps *every* possible supplier live through its last use.
A relation cannot extend a local's storage duration. It is checked statically
and does not add runtime lifetime objects.

## Borrowed records

```nebula
struct Slot<'a, T> { ref 'a item: T }

fn select<'long, 'short, T>(ref 'long a: T, ref 'short b: T, first: Bool)
  -> Slot<'short, T> where 'long: 'short {
  if first { return Slot(a) }
  return Slot(b)
}

fn main() -> Void {
  let a = 0
  let b = 0
  let slot = select(a, b, false)
  slot.item = 42
  expect_eq(b, 42)
}
```

A record declares one lifetime before its optional type parameters. Each
`ref` field names that lifetime and takes an exclusive borrow of a rooted
place at construction. The record can also own scalar fields. Updating
a reference field writes through to the caller's storage. References do
not rebind. The compiler checks both duplicate places and overlapping
shared or region-backed handles.

Bind the constructor or a factory result with `let`. Pass a whole record
to a synchronous function with a concrete record parameter such as
`ref slot: Slot<Int>` or `ref slot: Slot<'a, Int>`. Use only one lifetime
annotation on a parameter. For an output, `Slot<Int>` infers a lifetime
from one reference input. An explicit `Slot<'a, Int>` identifies the input
group. Returning a local record by value is allowed if all its references
come from eligible inputs. Returning a reference to the local record's
own scalar storage is rejected, including through a helper.

The current subset excludes whole-record copies or reassignments, capture,
type erasure, independent lifetimes within one record, nested borrowed
records, whole-record patterns, fields in other aggregates, heap or shared placement, suspending
loans and external signatures. A reference field cannot target a callable,
task or future. These limits also apply when a generic call would hide the
borrowed record. The hosted C++ emitter binds reference members directly
to the original lvalues. Their layout is private to the compilation.

## Analysis

The compiler follows local references backwards from their uses through
control-flow predecessors to their declarations. The source can be reused
after the last use on a path. A later iteration that uses an alias keeps the
loan active on the back-edge. Reborrows protect intermediate bindings too.
Use a field as the input to narrow the protected place. A call returning a
reference conservatively protects every possible input in its result lifetime.

Across source modules and path dependencies, direct calls use the qualified
function identity. When there is one eligible input and all return sites
prove the same projection, the checker protects just that path. For example,
`open_debit(ledger)` may borrow `ledger.debit` while `ledger.credit` remains
writable. A forwarding function can preserve the projection through another
module. Multiple possible paths, recursive cycles without a proved source,
and opaque projections keep the declared input protected. Summaries are
rebuilt from the current program and never trusted from a foreign binary.
See the [library](../tests/fixtures/lending/library/src/lending.nb),
[relay](../tests/fixtures/lending/app/src/relay.nb) and
[caller](../tests/fixtures/lending/app/src/main.nb).

Ownership inference distinguishes independent copies from handles to shared
and region storage. Assignments replace the handle's set of possible
allocation sites. A join takes their union. Aliases of the same allocation
must respect the same field path rules. This analysis is conservative at
joins and repeated allocation sites. Opaque callees, uncertain recursion
summaries and explicit retention remain subject to [the existing escape
policy](escape_analysis.md).

## Diagnostics

| Code | Rejected operation |
| --- | --- |
| NBL-T160 | Unsupported borrow signature or use as a callback |
| NBL-T161 | Duplicate lifetime declaration |
| NBL-T162 | Unbound input or output lifetime |
| NBL-T163 | Lifetime without a reference input |
| NBL-T164 | Missing or ambiguous result lifetime |
| NBL-T165 | Invalid local loan initializer or type |
| NBL-T166 | Returning storage outside the declared lifetime |
| NBL-T167 | Passing a local loan to a potentially retaining callee |
| NBL-T168 | Local loan across suspension |
| NBL-T169 | Overlapping access during a live local loan |
| NBL-T170 | Unproven non-retention of a bounded input |
| NBL-T171 | Overlap through distinct handles in a statement |
| NBL-T172 | Duplicate or reflexive outlives relation |
| NBL-T173 | Invalid borrowed record declaration |
| NBL-T174 | Lifetime argument on a type without borrowed fields |
| NBL-T175 | Unsupported field, nested record or record parameter |
| NBL-T176 | Reference field has no rooted storage in lowered code |
| NBL-T177 | Destructuring or matching a borrowed record as a whole |
| NBL-T178 | Illegal copy, rebinding, erasure or missing factory lifetime |

`CHK-281` through `CHK-288` cover rejected signatures and lifetime conflicts.
`RUN-150` through `RUN-156` cover value copies, aliases, control-flow paths,
owned storage, handle replacement, async boundaries, shadowing and strict regions.

`CHK-360` through `CHK-375` cover field lifetimes, forbidden escapes,
suspension, alias conflicts, qualified calls and the language server.
`RUN-190` through `RUN-196` exercise mutation, transitive shortening,
cross-package projections, region-local reborrows, shadowing and string snapshots.
