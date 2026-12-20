# Recursive destructuring and match patterns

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

A struct can be matched directly, inside an enum payload or inside another
struct. For a pair of optional records, this match uses both fields and
leaves unmentioned fields unconstrained.

```nebula
match pair {
  { left: Present({ value: x }), right: Present({ value: y }) } if x > y => x,
  { left: Present({ value: x }), right: Present({ value: y }) } => y,
  { left: Absent() } => 0,
  { right: Absent() } => 0,
}
```

## Pattern syntax

```ebnf
StatementArm    ::= Pattern [ "if" Expr ] "=>" Block
ExpressionArm   ::= Pattern [ "if" Expr ] "=>" Expr
Pattern         ::= "_" | Bool | VariantPattern | StructPattern
VariantPattern  ::= Ident [ "(" [ PayloadPattern ] ")" ]
PayloadPattern  ::= "_" | Ident | Bool | StructPattern
                  | Ident "(" [ PayloadPattern ] ")"
StructPattern   ::= "{" Field { "," Field } [ "," ] "}"
Field           ::= Ident [ ":" PayloadPattern ]
LetStruct       ::= "let" LetPattern "=" Expr
LetPattern      ::= "{" LetField { "," LetField } [ "," ] "}"
LetField        ::= Ident [ ":" ( "_" | Ident | LetPattern ) ]
```

A bare identifier in payload or field position binds the whole value.
For example, `Some(None)` binds a variable named `None`. Write
`Some(None())` or `{ choice: None() }` to test a nested zero-payload
variant. At the root of an arm, `None` and `None()` are equivalent.

An unlabelled binding such as `{ value }` is shorthand for
`{ value: value }`. A field name may occur once per record pattern.
Binder names must be unique across the entire pattern, including sibling
records. The same names may appear in separate arms. Every named field
is checked, including discarded fields. Empty record patterns are rejected.

A `let` pattern must bind or discard unconditionally at every depth.
For example, `let { left: { value: x }, right: { value: y } } = read()`
evaluates `read()` once and introduces `x` and `y` in the surrounding scope.
For a [borrowed record](lifetimes.md), read the referenced field first.
Matching or destructuring the record itself would copy references (`NBL-T177`).
Use a match for Bool and variant tests. Pattern nesting shares the parser's
recursion budget.

A generic payload can instantiate to `Void`. In that case its pattern
must discard the value. For example, `Some(Ok(_))` matches the success
case of `Option<Result<Void, String>>`, while `Some(Ok(x))` tries to bind
a value that does not exist and is rejected.

Each constructor has at most one payload. A guard follows the complete
pattern and can inspect bindings from every nested field.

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

A binder or discard covers its entire value. A record pattern covers the
intersection of its field conditions, independent of field order. For
example, `{ left: true }` and `{ right: true }` together still miss
`{ left: false, right: false }`. Covering each field separately does not
prove exhaustiveness. The checker accounts for unions of earlier arms
when deciding whether a later arm is useful. For a two-variant result,
`Some(Ok(_))` and `Some(Err(_))` already cover every `Some`, making a
subsequent `Some(rest)` unreachable.
Recursive enum types need only the finite paths inspected by the arms.

Guarded arms never contribute to exhaustiveness, even with a literal
`true` guard. An unguarded arm may therefore repeat a guarded pattern.
An earlier unguarded pattern or combination of patterns can make a later
guarded arm unreachable. This also applies to guarded wildcards.

The checker reports duplicate or unreachable arms with `NBL-T111`,
unknown variants with `NBL-T112`, incompatible tests with `NBL-T113`,
missing cases with `NBL-T114`, and wrong payload arity with `NBL-T115`.
Nested struct bindings use the ordinary field and binding diagnostics.
A missing-case diagnostic gives a representative uncovered combination
when a field test splits a record. It retains the full list of missing
cases for unary enum and Bool matches.

Coverage decisions share repeated subproblems and inspect only tested
paths. To keep adversarial input bounded, coverage permits 512 nested
decisions and 524,288 units of work per match. Each new union subproblem
costs two units plus the number of explicit edges copied. Each pattern
also permits at most 65,536 type nodes across projected fields and
payloads, with a maximum projected type depth of 512. This bounds generic
arguments that duplicate themselves at each recursive constructor.
Exceeding a limit reports `NBL-T211` and rejects the program. Splitting a
large match into separate decisions can reduce the work per match.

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

`RUN-210` through `RUN-212` execute recursive record patterns, counted
subjects, local guard mutations, falling through after a failed test,
fallible and suspending guards, and a boxed generic tree.
`CHK-400` through `CHK-407` cover diagnostics, outstanding loans, region
escape, a concrete truth-table comparison, complexity limits, formatter
round trips, language-server navigation and control-flow edges.
