# Generics policy

Nebula checks explicit generic declarations and specializes calls statically.
[Interface constraints](interfaces.md) select concrete implementations during typechecking.
Unconstrained type parameters use backend templates.

## Surface syntax

Generic parameters are currently supported on `struct`, `enum`, `fn`, and `interface` items:

```nebula
struct Pair<T, U> {
  left: T,
  right: U,
}

enum Result<T, E> {
  Ok(T)
  Err(E)
}

fn swap<T, U>(pair: Pair<T, U>) -> Pair<U, T> {
  Pair<U, T>(pair.right, pair.left)
}
```

Types may instantiate zero or more explicit type arguments:

```nebula
Pair<Int, String>
Result<Pair<Int, Int>, String>
```

Function calls do not yet support explicit call-site type arguments. Generic function
instantiation is inferred from value arguments and expected result context.

## Semantics (compiler contract)

- **Item-level generics only**: generic parameters belong to `struct`, `enum`, `fn`, and `interface`.
- **Explicit type instantiation**: generic types must be written with the required number of type
  arguments.
- **Argument-driven function inference**: generic functions are instantiated from call arguments,
  with expected-type context used where the implementation supports it.
- **Invariant**: no variance rules are defined.
- **Monomorphized**: the compiler may emit specialized code for each instantiated type.
  - In the C++ backend bootstrap, this maps to C++ templates.

### Checking arguments

Inferring a standalone argument type does not evaluate the argument or start a
borrow. The compiler checks the arguments in source order against the instantiated
parameters. Only this check reports diagnostics and records the argument's borrows.
For example, `id(bump(x))` borrows `x` once when `bump` takes `ref x`. Reading `x`
again in `id(bump(x)) + x` still violates [statement exclusivity](safety_contract.md#ref-exclusivity-boundary).

A constructor with no arguments can use the expected type arguments of the same
struct. This does not supply missing field values. A fieldless `Holder<T>` can
use `return Holder()` in a function returning `Holder<Int>`. A `Holder<T>` with a
required field rejects the same call with `NBL-T060`.

## Current intentional restrictions

- Interface bounds apply to functions. Methods cannot declare additional type parameters.
- No explicit call-site specialization syntax such as `foo<Int>(x)`.
- No runtime generic dispatch or erased generic containers.
- Generic `extern fn` declarations are rejected because the host ABI contract is not yet defined.

## Typechecker rules

- Using a generic type without the required type arguments is an error.
- Supplying type arguments to a non-generic type is an error.
- Generic function calls that do not provide enough information to infer all type parameters are an
  error.
