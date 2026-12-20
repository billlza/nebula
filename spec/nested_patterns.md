# Nested match patterns

Both match statements and match expressions can inspect an enum inside
another enum payload. For an `Option<Result<Int, String>>` subject, the
following expression covers all three possibilities.

```nebula
match value {
  Some(Ok(x)) => x,
  Some(Err(_)) => -1,
  None => 0,
}
```

## Pattern syntax

```ebnf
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
syntax. Guards, top-level struct patterns, and tests inside struct fields
are outside this grammar. Pattern nesting shares the parser's recursion
budget.

## Evaluation and checks

The subject is evaluated once. Arms are tried in source order. A nested
test reads its payload only after the enclosing tag matches. If the test
fails, matching resumes with the next arm of the original subject.
Only the selected arm evaluates its block or expression, including any
`?` propagation. Bindings are local to that arm, with type arguments
substituted at every level. Expression arms must agree on a result type.

A binder, discard or valid struct destructure covers its entire payload.
A nested constructor or Bool test covers only that case. The checker tracks
covered cases at each tested level, so `Some(Ok(x))` may precede
`Some(rest)`. Reversing the two makes the narrower arm unreachable.
Together, `Some(Ok(_))` and `Some(Err(_))` already cover every `Some`
of a two-variant result. A following `Some(_)` is then unreachable.
Recursive enum types need only the finite paths inspected by the arms.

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
