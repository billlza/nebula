# Static interfaces and constrained generic functions

This compiler implements a static subset of [RFC 0003](../rfcs/0003-traits-protocols.md).
Conformance is explicit. A matching free function or a method with the same name never supplies an
implementation.

```nebula
interface Eq<T> {
  fn eq(left: T, right: T) -> Bool
}

struct Point {
  x: Int
  y: Int
}

impl Eq<Point> {
  fn eq(left: Point, right: Point) -> Bool {
    return left.x == right.x && left.y == right.y
  }
}

fn same<T>(left: T, right: T) -> Bool where T: Eq<T> {
  return Eq<T>.eq(left, right)
}

fn main() -> Int {
  if same(Point(1, 2), Point(1, 3)) { return 1 }
  return 0
}
```

## Declarations and selection

- `interface`, `impl` and `where` are contextual words. An interface has one or more distinct
  type parameters and at least one uniquely named synchronous requirement. Methods use ordinary
  parameters and return types. Omitting a return type means `Void`.
- An implementation names a visible interface and supplies concrete value types for all its
  parameters. Primitives other than `Void`, structs and enums, including concrete generic instances,
  are supported. A bare callable type cannot be an implementation argument. Interface names resolve
  in the declaring module and its direct imports. Each fully qualified interface and semantic type
  tuple admits one implementation across the reachable compilation units. Declaration order and
  parameter names do not affect conformance.
- The implementation must provide exactly the required methods with matching types, argument order,
  `ref` positions and `@unsafe` status. The ordinary unsafe-context and borrow checks apply inside
  implementations and to qualified calls. Method bodies must be present in implementations and
  absent from requirements. Method-level generics, asynchronous requirements, block annotations
  and annotations other than `@unsafe` on methods are unsupported.
- A function can require several comma-separated bounds after its return type. For example,
  `where T: Convert<T, U>, T: Eq<T>` requires both interfaces. All interface arguments must be
  bare type parameters of the function. The subject before the colon is the first argument.
  A repeated bound is invalid.
- A qualified call such as `Convert<T, U>.apply(x, y)` requires the exact corresponding bound.
  In particular, an explicit `impl Eq<Int>` does not make `Eq<Int>.eq(1, 2)` available in
  unconstrained code. Call a constrained function directly and let its arguments select each
  implementation. A generic caller may forward a matching bound with renamed type parameters.
  Every bound must be satisfied, including requirements that the body never calls.
- Constrained functions cannot be used as callable values, invoked via mapped method sugar,
  exported through the C ABI, or used as entry, test or benchmark functions. Generic externs
  remain unsupported. A bare interface is a compile-time declaration. The hosted compiler
  can also store an explicit [owned dynamic value](dynamic_interfaces.md) of type `dyn<I>`.

## Lowering and tooling

The typechecker checks the abstract body even without callers. Concrete calls select all required
implementations and queue one instance per function and distinct selection. Recursive references
reuse that instance. The current compiler rejects more than 4,096 distinct constrained instances
per compilation. Type parameters outside the constraints continue to use existing backend templates.
For static constraints, instantiated bodies and implementation functions reach NIR. Qualified calls carry
the concrete direct target, so ownership and region analysis see the selected method. No runtime
interface metadata, virtual dispatch or implicit allocation is required.

The formatter preserves comments, qualified calls and bounds. The language server displays
interface and implementation methods in the document outline and includes bounds in function
signatures. A qualified call with one selected implementation navigates to that method. If no
instance or several distinct implementations are known, navigation uses the requirement declaration.
This feature makes no new freestanding target, runtime or C ABI support claim.

## Diagnostics and verification

| Code | Rejected condition |
| --- | --- |
| NBL-T150 | Unknown or ambiguous interface |
| NBL-T151 | Wrong number of interface arguments |
| NBL-T152 | Missing required method |
| NBL-T153 | Parameter, return, reference or safety mismatch |
| NBL-T154 | Duplicate reachable implementation |
| NBL-T155 | Unsatisfied constraint at a generic call |
| NBL-T156 | Invalid or repeated bound |
| NBL-T157 | Unavailable requirement or unsupported indirect use of a constrained function |
| NBL-T158 | Constrained C ABI export |
| NBL-T159 | Unsupported interface feature, entry signature or specialization limit |

The executable examples are `RUN-130` (two implementations and emitted direct calls), `RUN-131`
(two parameters, mutation and system/no-std execution) and `RUN-132` (imports, recursion and
multiple bounds). `CHK-260` through `CHK-265` exercise declaration and call diagnostics, borrow
and safety checks, strict region escape, cross-module coherence, formatting and LSP navigation.
