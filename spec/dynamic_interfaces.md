# Owned dynamic interface values

The hosted C++23 compiler supports explicit dynamic dispatch for a subset of
[static interfaces](interfaces.md). This is a source-language feature. The
representation stays private to one compilation. Hosted libraries can also
accept [external providers](host_dispatch.md) through an opt-in C adapter.
Neither form is available in the freestanding or system profile.

```nebula
interface Scale<T> {
  fn apply(input: T, amount: Int) -> Int
}

struct Factor { value: Int }

impl Scale<Factor> {
  fn apply(f: Factor, amount: Int) -> Int { return f.value * amount }
}

impl Scale<Int> {
  fn apply(base: Int, amount: Int) -> Int { return base + amount }
}

fn choose(multiply: Bool) -> dyn<Scale> {
  if multiply { return dyn<Scale>.from(Factor(5)) }
  return dyn<Scale>.from(12)
}

fn main() -> Int {
  let op = choose(argc() > 1)
  return op.apply(3) + op.apply(4)
}
```

The executable returns 31 without an extra argument and 35 with one. Both calls
use the same value. The caller supplies only the arguments after the receiver.

## Construction and method selection

- `dyn<I>` names an interface value. `I` must be a bare, unambiguous interface
  name visible in the current unit. A visible user type or interface named
  `dyn` retains its ordinary meaning. Bare interface types stay unavailable.
- `dyn<I>.from(value)` evaluates its one argument and stores an owned snapshot.
  The concrete type must have an explicit `impl I<Concrete>` in the reachable
  units. A generic function can pack a bare type parameter `U` when it has the
  exact bound `where U: I<U>`. Each concrete specialization rechecks eligibility.
  There is no implicit conversion to a dynamic value.
- A value can be returned, passed, stored in a field or captured by a closure.
  Assigning a new value replaces the receiver. Existing copies keep their
  original payload. An interface's qualified declaration determines identity,
  including when two modules use the same local name.
- `value.method(args)` looks up the requirement on the erased interface.
  Each argument and the receiver are evaluated once. The selected implementation
  receives the stored value as its first argument. A free function or mapped
  struct method cannot provide missing evidence. The language server resolves
  a dynamic method token to the requirement declaration.

## Eligibility and safety

An interface has exactly one type parameter `T`. Every requirement must be
safe and synchronous. Its first parameter takes `T` by value. Other parameters
and results can be `Int`, `Float`, `Bool`, `String`, source structs or source
enums, including concrete generic instances. Results can also be `Void`.
Every parameter is passed by value. A second occurrence of `T` is forbidden,
even inside a type argument such as `Box<T>` or a result such as `Option<T>`.
A concrete `Box<Int>` is allowed even if its declaration calls its own parameter
`T`. A caller supplies the exact nominal type and type arguments required by
the method.

Ordinary interface conformance still checks signatures, safety, coherence and
method bodies. Dynamic types are unavailable in interface and implementation
signatures. A static interface may have requirements outside this subset.

Receivers and method values share the same ownership rules. The compiler
checks every requirement, including unused methods, after resolving all fields
and enum payloads. It follows generic arguments as well as declared layouts,
including cyclic enum layouts.
Callbacks, borrowed records, nested dynamic values, standard-library aggregates (including
`Task` and `Future`) and native resource handles are excluded. Ineligible
static implementations never become variants. At least one eligible implementation
is needed for a dynamic value. Source code cannot name the internal variants or
recover the original receiver by pattern matching.

The usual [region rules](region_semantics.md) apply to packing and method
effects. In particular, strict region checking rejects an escaping allocation
and sees a receiver or argument retained by any possible target. Hosted default
promotion retains its ordinary diagnostic. Neither native imports nor public C ABI exports
can carry dynamic values, including inside a callback or another aggregate.
A [scalar C export](interop_c_abi.md) can dispatch internally and return a
scalar field from the resulting aggregate. `ABI-020` exercises this path.

## Lowering

The frontend generates one private tagged union per used interface, plus one
ordinary function per called dynamic method. Each function matches the receiver
exhaustively and calls the already checked implementation in that arm. The NIR
call graph therefore exposes every possible target to ownership and escape
analysis. The backend orders concrete generic arguments before by-value uses.
The current C++ representation uses `std::variant`. Its storage cost depends
on the largest eligible receiver and a dispatch can test several tags. For ordinary
interfaces all targets come from the reachable compilation units.

A marked `@host_interface` can also have a host arm. It invokes the
provider selected at the call boundary, even when the compilation
contains no local implementation. Its callback signatures, ownership
and failure behavior follow the [host protocol](host_dispatch.md).

Static constraints keep their direct specialized calls. The compiler emits no
dynamic union or dispatcher for an interface used only statically.

## Diagnostics and verification

| Diagnostic | Cause |
| --- | --- |
| NBL-T150 | Unknown or ambiguous interface |
| NBL-T190 | Invalid dynamic type form, declaration context or interface arity |
| NBL-T191 | A requirement is outside the object-safe subset |
| NBL-T192 | No explicit implementation or matching generic bound |
| NBL-T193 | Receiver layout cannot be copied into a dynamic value |
| NBL-T194 | Expected a single argument to the `from` factory |
| NBL-T195 | Unknown method on the erased interface |
| NBL-T196 | An extern signature contains a dynamic value |
| NBL-T197 | Dynamic values requested with system or no-std settings |

Existing diagnostics cover argument checking, borrows, public C ABI safety,
conformance and region escape. `CHK-320` through `CHK-327` exercise those
boundaries, the formatter and language-server navigation. `RUN-170` runs the
same binary twice and checks the emitted static and dynamic calls. `RUN-171`
covers separate modules, generic erasure, side effects and closure snapshots.
`RUN-172` covers generic layout ordering and region-local use.
`RUN-200` checks nested generic arguments and results, mutation isolation and
contextual construction of enum variants. `RUN-201` dispatches recursive enum
values across modules. `CHK-380`, `CHK-381` and `CHK-383` cover excluded
layouts, region escape through another target, nominal type mismatches and
conflicts with an active `ref` argument.
