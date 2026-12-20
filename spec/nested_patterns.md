# Nested match patterns

Both match statements and match expressions can inspect an enum inside
another enum payload. For an `Option<Result<Int, String>>` subject, the
following expression covers all three possibilities.

```nebula
match value {
  Some(Ok(x)) if x > 0 => x + 1,
  Some(Ok(x)) => x,
  Some(Err(_)) => -1,
  None => 0,
}
```

## Pattern syntax

```ebnf
StatementArm    ::= Pattern [ "if" Expr ] "=>" Block
ExpressionArm   ::= Pattern [ "if" Expr ] "=>" Expr
Pattern         ::= "_" | Bool | VariantPattern
VariantPattern  ::= Ident [ "(" [ PayloadPattern ] ")" ]
PayloadPattern  ::= "_" | Ident | Bool | StructPatternPayload
                  | Ident "(" [ PayloadPattern ] ")"
```

A bare identifier in payload position always binds the whole payload.
For example, `Some(None)` binds a variable named `None`. Write
`Some(None())` to test a nested zero-payload variant. At the root of
an arm, `None` and `None()` are equivalent variant patterns.

A generic payload can instantiate to `Void`. In that case its pattern
must discard the value. For example, `Some(Ok(_))` matches the success
case of `Option<Result<Void, String>>`, while `Some(Ok(x))` tries to bind
a value that does not exist and is rejected.

Each constructor has at most one payload. A payload pattern can test
`true` or `false`, bind a name, discard with `_`, test another constructor,
or destructure fields of a struct, as in `Some(Ok({ x, y: other, z: _ }))`.
Struct field entries retain their existing binding, renaming and discard
syntax. A guard follows the complete pattern. Top-level struct patterns
and tests inside struct fields are outside this grammar. Pattern nesting
shares the parser's recursion budget.

## Evaluation and checks

The subject is evaluated once. Arms are tried in source order. A nested
test reads its payload only after the enclosing tag matches. If the test
fails, matching resumes with the next arm of the original subject.
After all tests succeed, the arm binds its payload and evaluates its
optional guard once. The guard must be `Bool` (`NBL-T210`). A false
guard resumes matching at the next arm. A `?` that encounters an error
returns it from the enclosing function. Only the selected arm evaluates
its block or result expression. Expression arms must agree on a result type.

Each binding is in scope for its own guard and body, with type arguments
substituted at every level. Passing a binder by `ref` gives the guard a
mutable arm-local value. Its changes are visible in the selected body.
On rejection, later arms bind from the original subject. Effects on outer
variables persist. As with an `if` condition, calls within one guard share
a borrow window. Earlier active borrows remain in force. Temporary borrows
end after the guard, and potentially escaping references still participate
in the [cross-statement checks](safety_contract.md#ref-exclusivity-boundary).

For example, both guards below may inspect `x`. A negative value causes
the first guard to fail and the second to succeed.

```nebula
match value {
  Some(Ok(x)) if x > 0 => { return x }
  Some(Ok(x)) if x < 0 => { return -1 }
  _ => { return 0 }
}
```

A binder, discard or valid struct destructure covers its entire payload.
A nested constructor or Bool test covers only that case. The checker tracks
covered cases at each tested level, so `Some(Ok(x))` may precede
`Some(rest)`. Reversing the two makes the narrower arm unreachable.
Together, `Some(Ok(_))` and `Some(Err(_))` already cover every `Some`
of a two-variant result. A following `Some(_)` is then unreachable.
Recursive enum types need only the finite paths inspected by the arms.

Guarded arms never contribute to exhaustiveness, even with a literal
`true` guard. An unguarded arm may therefore repeat a guarded pattern.
An earlier unguarded pattern or combination of patterns can make a later
guarded arm unreachable. This also applies to guarded wildcards.

The checker reports duplicate or unreachable arms with `NBL-T111`,
unknown variants with `NBL-T112`, incompatible tests with `NBL-T113`,
missing cases with `NBL-T114`, and wrong payload arity with `NBL-T115`.
Nested struct bindings use the ordinary field and binding diagnostics.

## Regression coverage

`RUN-120` and `RUN-121` compile and run nested patterns, including generic
payloads, counted subject evaluations, shadowing, fallible arms, Bool
tests and recursive enums. `CHK-250` through `CHK-259` cover rejected
patterns, missing cases, region escape analysis and language-server
navigation. The formatter syntax and source-span tests check recursive
round trips and bounded parser depth.

`RUN-180` through `RUN-183` exercise guard order, local mutations,
short-circuiting, error propagation, loop control and suspension.
`CHK-340` through `CHK-352` cover guard diagnostics, control flow,
borrow origins, region escape and language-server navigation.

[RUN-184](../tests/fixtures/guarded_dispatch.nb) combines a returned borrow,
a constrained generic, owned dynamic dispatch and nested guards inside
an async closure. It checks both guard outcomes after suspension.

`RUN-185` checks suspension in a match subject and result. `CHK-353`
rejects overlapping handle accesses and a local loan spanning a guard's
suspension in both analysis profiles.
