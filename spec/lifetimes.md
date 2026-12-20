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
an `await` but cannot span a suspension. Anonymous references in data
structures, explicit outlives relations and shared read-only loans are outside
this syntax.

## Analysis

The compiler follows local references backwards from their uses through
control-flow predecessors to their declarations. The source can be reused
after the last use on a path. A later iteration that uses an alias keeps the
loan active on the back-edge. Reborrows protect intermediate bindings too.
Use a field as the input to narrow the protected place. A call returning a
reference conservatively protects every possible input in its result lifetime.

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

`CHK-281` through `CHK-288` cover rejected signatures and lifetime conflicts.
`RUN-150` through `RUN-156` cover value copies, aliases, control-flow paths,
owned storage, handle replacement, async boundaries, shadowing and strict regions.
