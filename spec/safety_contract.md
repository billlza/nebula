# Safety contract

## Goal

Nebula hardens safe-subset boundaries with explicit unsafe constructs:
- `@unsafe fn` on function items
- `unsafe { ... }` blocks for scoped opt-in

This contract turns boundary rules into compile-time enforcement.

## Core rules

| Rule | Behavior | Diagnostic |
| --- | --- | --- |
| Safe context calling unsafe-callable | Rejected | `NBL-U001` |
| `@unsafe` on non-function item | Rejected | `NBL-U002` |
| Invalid external escape/ownership contract annotation | Rejected | `NBL-U003` |

## Callable safety metadata

Unsafe-ness is part of callable signature metadata (`is_unsafe_callable`) and is checked on the
resolved callable target. This applies to both direct calls (`foo(...)`) and indirect calls via
function values/callbacks (`f(...)`), and method sugar calls (`obj.m(...)` -> `Type_m(obj, ...)`),
preventing future drift across call paths.

Method sugar remains in direct-call coverage because `obj.m(...)` is lowered to `Type_m(obj, ...)`
before indirect-target resolution. v0.3-b indirect resolution only applies to callable variables.

## Unsafe context model

A call is allowed when either condition is true:
- current function is annotated `@unsafe`
- current statement nesting is inside `unsafe { ... }`

Otherwise, calling an unsafe-callable emits `NBL-U001` (direct or indirect).

## Ref exclusivity boundary

A `ref` argument must be a local binding or a field path rooted in one, such as
`x`, `x.item` or `x.item.count`. A temporary value cannot supply a mutable location.
The same rule applies to direct calls, calls through function values and mapped
methods. A method taking `ref self` borrows its receiver, including the receiver's
fields.

The compiler identifies the root by its binding. Two bindings with the same
spelling in different scopes remain distinct. For accesses to the same binding,
compare entire field names from the root.

| First access | Second access | Overlap | Shared location |
| --- | --- | --- | --- |
| `x` | `x.item` | Yes | `x` |
| `x.item` | `x.item` | Yes | `x.item` |
| `x.item.count` | `x.item` | Yes | `x.item` |
| `x.item.count` | `x.item.limit` | No | — |
| `x.item` | `x.items` | No | — |

[CHK-033](../tests/cases/check/CHK-033-ref-field-refref-distinct-ok/case.toml)
covers distinct fields, including sibling names with a common text prefix.
[CHK-162](../tests/cases/check/CHK-162-ref-chained-field-prefix-overlap/case.toml)
covers an enclosing path and its descendant in both argument orders.

Conflicts are rejected as hard errors:
- `NBL-T090`: two `ref` arguments overlap on one alias location
- `NBL-T091`: a `ref` argument overlaps any non-`ref` argument on one alias location
- `NBL-T092`: after a `ref` borrow is established, same-statement read/write/reborrow on
  an overlapping alias location is rejected until statement end
- `NBL-T093`: later-statement read overlaps an active cross-statement borrow window
- `NBL-T094`: later-statement write overlaps an active cross-statement borrow window
- `NBL-T095`: later-statement re-borrow overlaps an active cross-statement borrow window

`NBL-T095` is only for re-borrow conflicts against borrows that were already active before the
current call. Same-call argument overlap remains `NBL-T090/NBL-T091`.

The type checker processes arguments from left to right. Its statement-local
window opens when a `ref` argument is bound and closes at the end of the statement.
Nested calls share that window. Each call also checks overlaps among its own arguments.

The NIR pass uses resolved call targets and escape summaries to determine which
borrows remain active across statements. It also tracks value origins, so different
bindings may still carry the same borrow token.

For escape-risk calls, Nebula also tracks cross-statement active borrow windows until current
lexical block end:
- direct call to `@unsafe` callable (always conservative)
- direct call with summary `KnownMayEscape` or `Unknown`
- resolved indirect call consumes callee summary with the same rule as direct calls
- unresolved indirect callable call (`f(...)`) stays conservative fallback
- unresolved/unknown external callable path (conservative default)

Summary precision model keeps legacy compatibility:
- `param_may_escape=false` => `KnownNoEscape`
- `param_may_escape=true && param_escape_unknown=false` => `KnownMayEscape`
- `param_may_escape=true && param_escape_unknown=true` => `Unknown`
- invariant: `param_escape_unknown=true` must imply `param_may_escape=true`

Profile split in v0.3-c is fixed:
- `fast`: non-trivial SCCs (self-recursive or mutual-recursive) are treated as `Unknown`
  without SCC fixpoint
- `deep`: non-trivial SCCs run fixpoint with iteration cap 64; overflow falls back to `Unknown`

Unknown source kinds are explicit in diagnostics:
- `TargetUnknown`: indirect call target cannot be resolved
- `UnknownExternal`: target is known but summary is unavailable
- `SummaryUnknown`: target is known but summary precision is unknown
- `UnknownUnsafeBoundary`: target is `@unsafe` (direct or resolved-indirect), always conservative
- `UnknownOrigin`: only for `ref` arguments whose origin cannot be reduced to tracked caller roots

Extern boundaries may opt into explicit escape/ownership contracts via item annotations on `extern fn`:
- `@returns_fresh`: returned value is not derived from any parameter
- `@returns_paramN`: returned value may depend on parameter `N`
- `@paramN_noescape`: parameter `N` is proven `KnownNoEscape`
- `@paramN_may_escape`: parameter `N` is proven `KnownMayEscape`
- `@paramN_escape_unknown`: parameter `N` stays conservative `Unknown`

Contract rules:
- Parameter indices are zero-based decimal numbers. An empty, malformed, overflowing or
  out-of-range index produces `NBL-U003`.
- bare `extern fn` remains opaque/conservative by default
- unspecified parameters inside a contract remain `Unknown`
- return path remains conservative unless `@returns_fresh` or one/more `@returns_paramN` annotations are present
- these annotations are only valid on `extern fn`; misuse emits `NBL-U003`

Window extension is computed on the `ref` argument subset only:
- extend only when an index `i` satisfies
  `args_ref[i] && (param_may_escape[i] || param_escape_unknown[i])`
- non-`ref` parameters must not trigger extension by themselves

Indirect target resolution uses CFG forward dataflow with join:
- `let v = fn_item` => `Known(fn)`
- `let v = u` => `Known(k)` only if `u=Known(k)`, otherwise `Unknown`
- callable `v = ...` assignment => `Unknown` kill
- `join(Known(a), Known(b)) = (a==b ? Known(a) : Unknown)`, `join(Unknown, x)=Unknown`

`ref` borrow tracking now carries analysis-only borrow tokens:
- token is created when a ref argument enters cross-statement active window
- token may flow through simple variable aliases only (`let y = x`, `y = x`)
- conflicts may be reported by alias overlap, token overlap, or unknown-origin conservative guard

Propagation rules for nested blocks:
- `for` body borrows conservatively propagate to outer block
- `unsafe` block borrows do not propagate out
- `region` block borrows do not propagate out

Priority rule: same-statement conflicts always report `NBL-T092`; they must not be replaced by
`NBL-T093/T094/T095`.
The cross-statement pass commits new borrows after evaluating the statement's
expressions. For an `if` or `while` condition or a `for` range, this occurs before
checking any body or alternative. The condition's own arguments still share a
single statement window.

A read-only function returning `c.value` as `Int`, `Float`, `Bool` or `String`
copies that value. The return alone does not extend a borrow of `c`. Calls that
may retain a reference, writes of derived data into fields and unsafe boundaries
still contribute their own escape effects. Replacing a scalar through a `ref`
parameter does not change which caller storage the parameter refers to.
Explicit external retention contracts apply even to scalar references.
See [copying a field](../tests/fixtures/ref_copy_lifetime.nb) and
[forwarding storage](../tests/fixtures/ref_scalar_contract.nb).

## Local loans and returned references

[Lifetime contracts](lifetimes.md) link a borrowed result to its legal inputs.
A local `let ref` binding protects the original storage until its last reachable use.
This analysis follows control-flow edges, including loops. Potential retention
by a callee remains a separate check. Distinct bindings of the same shared
or region-backed storage are checked for overlapping field paths after
representation inference.

A [borrowed record](lifetimes.md#borrowed-records) can mix independent
exclusive and shared references. A shared loan permits reads and blocks
overlapping writes, including implicit moves of the owner. A shared view
of an enclosing record also restricts access through mutable members.
Each leaf protects its possible inputs until the last use of that leaf or
a reborrow. Access to the whole record uses all its leaves. The compiler checks direct calls across the loaded package
graph by qualified identity. Only a unique, proved field path can narrow
the protected input. Copying a scalar through a bounded parameter does not
by itself retain that parameter. Nested calls are still checked for retention.
Whole-object refs without a bounded contract retain the ordinary field policy.

## Closure lifetimes

A [closure](closures.md) reads each captured local when created. This access
participates in the enclosing statement's borrow checks. Its body has its
own statement windows and unsafe scope. An explicit [capture loan](scoped_borrows.md)
must stay local. A borrowing callback may cross a synchronous call only
when all uses of the parameter have a proof of non-retention. Synchronous
closures may also declare `ref` parameters. Passing a
callable itself by mutable reference invalidates any known target.

The generated [C provider bridge](host_dispatch.md) uses validated, synchronous
by-value signatures. Its temporary UTF-8 views expire on return. The compiler
checks nested argument effects before applying the bridge's lifetime contract.
Unresolved user calls retain the conservative escape policy.

## IR and lowering

- AST/TAST/NIR preserve `Unsafe` statement nodes through analysis passes.
- Codegen lowers `unsafe { ... }` as a normal lexical block (`{ ... }`) with zero runtime overhead.

## Safe-subset leak guarantee boundary

The v0.2 guarantee covers, inside analyzable safe subset:
- heap object leaks
- shared strong cycles in analyzable ownership graph
- region resource destructor-miss scenarios

Crossing unknown boundaries (opaque external calls, dynamic containers, FFI) requires explicit
`unsafe` opt-in and exits the zero-leak strong guarantee scope.

## Diagnostic payload requirements

`NBL-U001` and `NBL-U002` must include:
- `code`, `category="unsafe-boundary"`, `severity`, `risk`
- `cause`, `impact`, `suggestions[]`
- `related_spans[]` (at minimum call site / annotation site; add callee span when known)

Default unsafe-boundary `risk` is `High` in v0.2.

## Examples

```nebula
@unsafe
fn raw_add(x: Int, y: Int) -> Int {
  return x + y
}

fn bad() -> Int {
  return raw_add(1, 2) // NBL-U001
}
```

```nebula
@unsafe
fn raw_add(x: Int, y: Int) -> Int {
  return x + y
}

fn ok() -> Int {
  unsafe {
    return raw_add(1, 2)
  }
}
```

## JSON examples

```json
{
  "code": "NBL-U001",
  "category": "unsafe-boundary",
  "severity": "error",
  "risk": "high",
  "cause": "safe context attempted to call a function marked @unsafe",
  "impact": "safe-subset guarantees do not apply across an unsafe boundary without explicit opt-in",
  "suggestions": [
    "wrap this call in unsafe { ... }",
    "or mark the enclosing function with @unsafe after manual audit"
  ],
  "related_spans": [
    {"line": 7, "col": 10, "end_line": 7, "end_col": 23}
  ]
}
```

```json
{
  "code": "NBL-U002",
  "category": "unsafe-boundary",
  "severity": "error",
  "risk": "high",
  "cause": "@unsafe annotation target is not callable",
  "impact": "unsafe boundary contract becomes ambiguous and cannot be audited reliably",
  "suggestions": [
    "remove @unsafe from this struct",
    "or move @unsafe to the function that performs unsafe operations"
  ],
  "related_spans": [
    {"line": 1, "col": 1, "end_line": 4, "end_col": 2}
  ]
}
```
