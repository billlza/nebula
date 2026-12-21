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

Borrowed return contracts use direct synchronous calls. A function with
a borrowed result cannot become a plain `Fn` value. Externs, exports,
interfaces, constrained functions and annotated functions cannot carry
these contracts. Local loans cannot be passed to a retaining callee.
[Scoped closures and async calls](scoped_borrows.md) allow explicit
capture loans and check which sources may survive suspension.

## Generic value results

A bounded function can copy a value from an input when the entire result
has value semantics. The check covers named functions, async body results
and lifted closures. It walks the declared fields, enum payloads and type
arguments. Recursive definitions are visited once. Type parameters that
affect the result create obligations for callers, including wrappers that
rename parameters or supply a nested type. Each function, parameter and
kind of obligation is propagated once, even across cycles.

For example, [a nested copy](../tests/fixtures/generic_clone.nb) and
[a recursive enum](../tests/fixtures/generic_recursive_copy.nb) remain
usable after the input changes. A hidden callback, resource handle,
borrowed record or opaque interface lacks this proof. The checker accepts
ordinary value types and the standard `Result` with proven payloads.
A generic substitution that violates the requirement reports `NBL-T252`.
Returning a reference still requires a matching source. Returning a
[borrowing closure](scoped_borrows.md#return-a-borrowing-closure) requires
a lifetime list. A nested call can retain an input regardless of the type
of the final expression. Such calls keep the ordinary retention check.

## Read-only loans

```nebula
fn sum(ref shared a: Int, ref shared b: Int) -> Int { return a + b }

fn main() -> Void {
  let x = 21
  let ref shared reader = x
  let ref shared second = reader
  expect_eq(sum(x, second), 42)
  x = 42
  expect_eq(x, 42)
}
```

Use `ref shared` for a parameter, a result or a field and `let ref shared`
for a local view. The word `shared` here grants read access. The separate
`shared T(...)` expression chooses shared ownership of an allocation.
A shared loan allows other readers, including reads through the original
place. It excludes overlapping writes, moves and exclusive borrows until
its last reachable use. An owning read makes a copy if a later alias still
needs the original value. A read-only result cannot become mutable through
inference, a return, an intermediate variable or a nested record.

An exclusive borrower can lend a read-only view. It regains write access
when the view expires. A shared view of a record makes all reachable
fields read-only, including fields declared with an exclusive `ref`.
A shared local view of a record requires an existing place. Bind a
factory result to an ordinary local first.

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

Declare one or more lifetimes before optional type parameters. Every
lifetime must be used. Each `ref` field names one of them and borrows a
rooted place at construction. The record can also own scalar fields. Updating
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

### Independent lifetimes and nesting

```nebula
struct Read<'a> { ref shared 'a n: Int }
struct Row<'x, 'y> { source: Read<'x> ref 'y output: Int }

fn build<'a, 'b>(ref shared 'a x: Int, ref 'b y: Int) -> Row<'a, 'b> {
  return Row(Read(x), y)
}

fn main() -> Void {
  let a = 40
  let b = 2
  let r = build(a, b)
  r.output = r.source.n + r.output
  a = 0
  expect_eq(r.output, 42)
  expect_eq(b, 42)
}
```

The first component of `Row<'a, 'b>` can borrow only from the group
supplying `'a`, the second from the group supplying `'b`. Written order
matters. A function may permute channels in the result. An outlives
edge can add sources to one group without changing the others. If
several fields name the same lifetime, callers protect the union of
its possible sources. An unlabelled record parameter may be used for
a whole-record loan. Use `ref r: Row<'a, 'b>` to distinguish inputs by
field. A reference result with multiple explicit input channels needs
an explicit lifetime. Without result arguments, a single unambiguous
input supplies the whole result.

Nested records can be constructed inline or supplied by a factory.
A field like `source: Read<'x>` stores the inner wrapper by value and
maps its fields onto the enclosing lifetimes. Passing `r.source` to
a typed record parameter borrows that part. A field
`ref shared 'x link: Read<'x>` borrows an existing wrapper, including
its owned scalar fields. Every lifetime on that target must be shortened
to the wrapper loan's lifetime. A callee cannot return a link to a
local wrapper even when the wrapper refers to caller-owned data.
[Linked views](../tests/fixtures/linked_views.nb) exercise both read-only
and mutable links. [Cross-package projections](../tests/fixtures/reading/app/src/relay.nb)
show a helper forwarding just one nested field.

The current subset excludes whole-record copies or reassignments, snapshot capture,
type erasure, whole-record patterns, embedding in non-borrowing aggregates,
heap or shared placement, unbounded async loans and external signatures. A reference field cannot target a callable,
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
function identity. When there is one eligible input and all
return sites agree on the projected paths, the checker tracks a separate
path per result leaf. For example,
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

The compiler builds layouts in dependency order. A layout can contain
up to 4,096 reference fields across 128 levels, including nested links.
Cyclic layouts are rejected. Each distinct output lifetime has one
source set. A function can have up to 65,536 entries across these sets.
The compiler diagnoses excess expansion before generating code.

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
| NBL-T180 | Wrong number of lifetime arguments |
| NBL-T181 | Write or exclusive access through a read-only path |
| NBL-T182 | Upgrade of a read-only result or storage to a mutable borrow |
| NBL-T183 | An inner lifetime differs from the loan of its enclosing wrapper |
| NBL-T184 | Cyclic layout or analysis limit exceeded |
| NBL-T185 through NBL-T189 | [Capture, escape and handle consumption errors](scoped_borrows.md#checks-and-limits) |

`CHK-281` through `CHK-288` cover rejected signatures and lifetime conflicts.
`RUN-150` through `RUN-156` cover value copies, aliases, control-flow paths,
owned storage, handle replacement, async boundaries, shadowing and strict regions.

`CHK-360` through `CHK-375` cover field lifetimes, forbidden escapes,
suspension, alias conflicts, qualified calls and the language server.
`RUN-190` through `RUN-196` exercise mutation, transitive shortening,
cross-package projections, region-local reborrows, shadowing and string snapshots.

`CHK-420` through `CHK-443` cover independent sources, permissions, nested
layouts, cross-package forwarding and escape checks. `RUN-220` through
`RUN-232` cover shared reads, controlled mutation, storage preservation,
nested loans, regions and path dependencies. `ABI-040` exercises these
loans inside a host adapter without passing a reference through the ABI.
