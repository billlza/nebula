# Nebula Language Reference

This reference is an implementation-anchored overview for the current Nebula compiler. It links to
focused specifications for details and uses these status labels:

- `implemented`: accepted by the current compiler and covered by contract tests or existing specs
- `preview`: usable but intentionally narrow or not part of a broad platform promise
- `experimental`: present as an early gate or policy check, not a release support promise
- `planned`: documented direction only; not implemented
- `not yet implemented`: explicitly outside the current language surface

Normative grammar lives in `spec/grammar.ebnf`. Diagnostics are listed in `spec/diagnostics.md`.

## Lexical Model

Implemented:

- whitespace separates tokens and is otherwise insignificant
- line comments start with `//`
- block comments use `/* ... */` and end at the first `*/`. A missing closing delimiter is a lexical error.
- identifiers match `[a-zA-Z_][a-zA-Z0-9_]*`
- integer literals support decimal plus `0b`/`0B`, `0o`/`0O`, and `0x`/`0X` prefixes
- numeric separators use `_` between digits only
- float literals support decimal fractions and `e`/`E` scientific notation
- string literals support common escapes: `\n`, `\r`, `\t`, `\"`, and `\\`
- boolean literals are `true` and `false`

Not yet implemented:

- a Unicode identifier policy
- raw string literals
- character literals
- user-defined literal suffixes

## Modules, Imports, And Packages

Implemented:

- an optional `module foo.bar` declaration may appear at file top
- `import foo.bar` imports modules in the current package
- `import dep::foo.bar` imports modules from a package dependency
- `nebula.toml` and `nebula.lock` drive package/workspace dependency resolution
- dependency sources include path, git, installed packages, and exact-version registry entries
- compiler-shipped bundled std modules are imported through `std::...`

Current bundled std imports include `std::task`, `std::time`, `std::env`, `std::result`,
`std::log`, `std::bytes`, `std::fs`, `std::net`, `std::http`, `std::http_json`, and `std::json`.
The support posture for those modules is documented in `spec/tooling_cli.md` and
`docs/support_matrix.md`.

## Primitive Types

Implemented:

- `Int`
- `Float`
- `Bool`
- `String`
- `Void`

Preview library/domain types:

- `Bytes` is provided by `std::bytes`
- `Future<T>` and `Task<T>` are provided by `std::task`
- `Result<T, E>` is provided by `std::result` and is also recognized by postfix `?`
- [`Vec<T>`](vectors.md) is provided by `std::vec` for hosted, checked element access

Not yet implemented:

- user-defined numeric widths
- a stable language-level collection hierarchy
- built-in nullable types

## Functions And Methods

Implemented:

- functions use `fn name(params) -> ReturnType { ... }`
- omitted return type means `Void`
- parameters may use `ref` for exclusive access or `ref shared` for read-only access
- [lifetime contracts](lifetimes.md) connect a `ref` result to named input lifetimes.
  Use `let ref` for a mutable alias and `let ref shared` to share a read.
  Name result lifetimes explicitly when inputs offer multiple possible sources.
  A relation such as `where 'outer: 'inner` permits a longer loan to be shortened.
- `main` may return `Void` or `Int`; `Int` maps to the host process exit code
- method sugar `value.method(args)` resolves to mapped functions with `self` in slot 0
- function types are `Fn(...) -> T` and `UnsafeFn(...) -> T`
- [closures](closures.md) use `fn(x: Int) -> Int { return x + base }`.
  A callback taking a mutable reference can be written as `Fn(ref Int) -> Void`.

Current restrictions:

- closures capture unlisted values by copy. [Borrowing literals](scoped_borrows.md) must stay local.
- explicit call-site generic specialization, such as `foo<Int>(x)`, is not implemented
- method declarations are not a separate item kind; current method syntax is call sugar

## Structs And Enums

Implemented:

- `struct Name { field: Type }`
- `enum Name { Variant(Type) }`
- generic `struct` and `enum` items
- [borrowed records](lifetimes.md#borrowed-records) with independent lifetimes for direct and nested fields
- field read/write through rooted field chains such as `x.f` and `x.f.g`
- rooted assignment targets such as `x.f = value`
- recursive `let` destructuring with irrefutable field patterns
- [record, enum and Bool patterns](nested_patterns.md) with nested fields and payloads
- bare zero-payload enum constructors in expected enum contexts

Current restrictions:

- assignment to a temporary-base postfix chain, such as `foo().x = value`, is not implemented

## Generics

Implemented:

- generic parameters on `fn`, `struct`, and `enum`
- explicit type arguments on generic types, for example `Pair<Int, String>`
- inferred generic function instantiation from arguments and expected result context
- monomorphized lowering through the current C++23 backend
- [static interfaces](interfaces.md) with explicit implementations, checked bounds
  such as `where T: Eq<T>`, and qualified calls such as `Eq<T>.eq(a, b)`
- [hosted dynamic dispatch](dynamic_interfaces.md) through explicitly owned values such as
  `dyn<Scale>.from(factor)`. Local implementations are fixed during compilation.
- [host interfaces](host_dispatch.md) with separately compiled providers selected by a C host

Not yet implemented:

- automatic plugin discovery, default methods, or generic methods
- variance rules
- runtime generic dispatch
- generic `extern fn` declarations

See `spec/generics_policy.md` and `spec/type_system.md`.

## Regions

Implemented:

- `region R { ... }` introduces a lexical allocation/lifetime domain
- region-origin values may be represented as region pointers in generated C++
- region values must not outlive their region unless promoted
- default escape behavior emits `NBL-R001` and auto-promotes to heap-safe representation
- `--strict-region` treats region escape as an error

Experimental:

- system-profile modes force strict-region behavior without requiring an explicit
  `--strict-region` flag

See `spec/region_model.md`, `spec/region_semantics.md`, `spec/escape_analysis.md`, and
`docs/system_profile.md`.

## Ownership And Promotion

Implemented:

- representation and ownership are tracked as a product model: stack, region, or heap
- heap ownership may be unique or shared
- explicit directives include `heap`, `promote`, `unique`, and `shared`
- default region escape promotion chooses unique ownership for single-owner flows
- alias fanout and conservative cross-function return paths promote to shared ownership
- promotion diagnostics expose machine-readable metadata through `NBL-R001`

Preview safety assist:

- borrow/exclusivity diagnostics such as `NBL-T090` through `NBL-T095`
- safe-subset shared-cycle diagnostics such as `NBL-S101`
- epistemic follow-up diagnostics such as `NBL-P010` and `NBL-X003`

See `spec/ownership_model.md`, `spec/static_analysis.md`, and `spec/safety_contract.md`.

## Unsafe Boundary

Implemented:

- `@unsafe fn` marks unsafe callable boundaries
- `unsafe { ... }` creates a scoped opt-in context
- safe calls to unsafe callables are rejected with `NBL-U001`
- `@unsafe` on non-function items is rejected with `NBL-U002`
- invalid external escape/ownership annotations are rejected with `NBL-U003`

The unsafe boundary marks where safe-subset guarantees stop. It is not a hardware, driver, or
kernel API.

See `spec/safety_contract.md`.

## Extern And FFI

Implemented:

- `extern fn` imports host-linked functions
- `@returns_fresh`, `@returns_paramN`, `@paramN_noescape`, `@paramN_may_escape`, and
  `@paramN_escape_unknown` describe narrow escape/ownership contracts for extern boundaries
- `@export @abi_c fn` exports top-level Nebula functions through the generated C ABI surface
- `nebula build --emit staticlib|sharedlib` emits a library and matching C header
- [versioned v1 function tables](interop_c_abi.md) check exported names and signatures before binding

The [compatibility suite](abi_compatibility.md) builds old and new participants separately.
[Host dispatch](host_dispatch.md) uses a separate versioned C adapter for `@host_export`.
Use [`@host_utf8`](host_dispatch.md#opting-into-utf-8) to opt into checked `String` exchange.
The [historical host suite](host_abi_compatibility.md) checks the earlier scalar adapter.

Current restrictions for scalar `@export @abi_c` functions

- only top-level non-generic functions are exportable
- `Int`, `Float` and `Bool` cross the C boundary by value. `Void` is a result only.
- `String`, `Result`, `struct`, `enum`, callable types, `ref` parameters, generic exports, and
  exported `extern fn` declarations are rejected

See `spec/interop_c_abi.md`.

## Result And Error Propagation

Implemented:

- `Result<T, E>` follows the `Ok(T)` / `Err(E)` convention from `std::result`
- postfix `?` requires the enclosing function to return `Result<T, E>`
- `?` unwraps `Ok` and propagates compatible `Err`
- mismatches are diagnosed with `NBL-T125`, `NBL-T126`, and `NBL-T127`

Not yet implemented:

- exceptions
- a generalized effect system

## Async And Task Model

Implemented:

- `async fn`
- [asynchronous closures](closures.md#asynchronous-closures) with snapshots or explicitly borrowed captures
- prefix `await expr`
- `spawn(fut)`
- async `main`, `@test`, and `@bench` harness paths
- single-thread cooperative runtime backed by the bundled runtime and [reactor I/O](fault_containment.md)
- experimental [`join_threaded` and `join_pair`](scoped_borrows.md#borrow-across-a-native-thread) for two scoped workers
- `await` diagnostics such as `NBL-T132`, `NBL-T133`, and `NBL-T134`

Current restrictions:

- async blocks and async move blocks are not implemented
- borrowed inputs to a named async function require [explicit lifetimes and a scoped future](scoped_borrows.md)
- async closure parameters must be owned. Only explicitly listed captures may borrow storage.
- the current runtime is hosted; it is not a freestanding scheduler or kernel facility

## Match And Control Flow

Implemented:

- `if` / `else`
- `for` integer ranges with `..`, `..<`, and `...`
- `while`
- `break` and `continue`
- statement-form `match`
- expression-form `match`
- [pattern guards](nested_patterns.md) evaluated after binding the payload
- exhaustiveness checks for combinations of field, enum and Bool tests using unguarded patterns

Current restrictions:

- `let` accepts only unconditional bindings and discards
- a borrowed record must be accessed through its fields before matching

## System Profile Relationship

Experimental:

- `--profile system`
- `--target system`
- `--target freestanding`
- target triples containing `-none`
- `--no-std`
- `--panic abort|trap`

The current system profile is a compiler/CLI contract gate. It rejects hosted bundled std imports,
forces strict-region diagnostics, rejects unwind policy, and records target/profile/panic markers in
generated C++ artifacts.

It does not implement a freestanding runtime, no-std standard library, kernel target, boot path,
driver API, interrupt model, MMU model, syscall ABI, scheduler, or backend-independent object-code
pipeline.

See `docs/system_profile.md`, `docs/universeos_convergence.md`, and
`docs/universeos/gate_registry.md`.

## Experimental freestanding byte operations

`check --target x86_64-unknown-none --panic trap` and both exact object requests
(`build --emit freestanding-object` and [`build --emit native-object`](native_object.md))
enable seven target-specific intrinsics.
The system profile implies no-std. Hosted builds, `--no-std` alone, other targets and
other panic policies do not install these builtins.

| Expression | Result | Contract |
| --- | --- | --- |
| `x86_in8(port)` | `Int` | Read one unsigned byte from an integer literal port in 0..65535. |
| `x86_out8(port, value)` | `Void` | Write one `Int` in 0..255 to a literal port in 0..65535. |
| `x86_halt()` | `Void` | Disable maskable interrupts and halt the local CPU in a loop. Execution never returns. |
| `literal_byte_at(text, i)` | `Int` | Read an unsigned byte from a string literal, or return -1 at exactly the end. |
| `x86_load64(address)` | `Int` | Read one aligned 64-bit word at the supplied virtual address. |
| `x86_store64(address, value)` | `Void` | Write one aligned 64-bit word at the supplied virtual address. |
| `uos_syscall(number, arg)` | `Int` | Enter the UniverseOS user gate with a literal number from 0 through 65535 and one `Int` argument. |

Every operation except `literal_byte_at` requires an explicit `unsafe` context.
Inside that block the object emitter accepts direct writes and halt statements,
and direct reads or syscall results assigned to existing `Int` locals. Halt
stops this CPU. Nested target effects, indirect calls, unrelated statements in
the block and user-supplied assembly are outside the contract. Callers must
establish the device, mapping, privilege and trap-handler preconditions.

```nebula
let status = 0
unsafe {
  status = x86_in8(1021)
}
if status != 255 && (status / 32) % 2 == 1 {
  unsafe {
    x86_out8(1016, 65)
  }
}
```

`literal_byte_at` operates on at most 4096 decoded bytes, including embedded zeroes.
It takes a byte offset, independent of Unicode character boundaries. The end value for
`literal_byte_at("", 0)` is -1. Out-of-range literal operands produce `NBL-T272`.
Dynamic indices below zero or past the end and dynamic output bytes outside 0..255
trap before memory access or port output. Each dynamic operand is evaluated once.
The literal has static storage. The operation supplies no runtime string object,
heap allocation or raw pointer. See `BLD-030` and the
[Nebula boot payload](../boot/uos-x86_64-limine-v1/smoke/kernel.nb).

Word operations use the address bit pattern in the current address space.
Literal addresses must be multiples of eight. A dynamically misaligned address
traps before the access and before evaluating a store value. An aligned address
can still cause a CPU fault. The instructions have compiler memory barriers
and supply no atomic ordering, ownership or lifetime checks.

Within this object profile, function arguments, arithmetic and comparisons
evaluate their effectful operands once from left to right. `&&` and `||` retain
short-circuit evaluation. The [user program](../boot/uos-x86_64-limine-v1/smoke/task.nb)
checks the result on a real mapped page. The syscall template uses `int $0x80`
with RAX as the number and result, RDI as the argument. It requires the
[UniverseOS user gate](../docs/universeos/x86_64_guest.md#user-gate-v1).

## Freestanding scalar exports

One root-package `@entry fn name() -> Void` supplies
`__nebula_uos_payload_entry_v1`. Its wrapper traps on return. The loader
adapter owns `_start`. Other root-package functions can expose scalar symbols
through `@export` and `@abi_c` together.

```nebula
@export
@abi_c
fn choose(value: Int, enabled: Bool) -> Int {
  if enabled { return value }
  return 0
}
```

This emits `nebula_uos_v1_i_ib_choose`. A C caller declares
`extern int64_t nebula_uos_v1_i_ib_choose(int64_t, _Bool);`.
The symbol contains a version, result code, parameter codes and local name.
`i` denotes signed 64-bit `Int`, `b` denotes `Bool`, `v` a `Void` result and
`n` an empty argument list. Use at most six by-value scalar arguments and
64 exports per object. Names must be unique ASCII identifiers of at most
96 bytes across the root package. Dependency annotations grant no exports.
References, aggregates, floating-point values, generics, async functions
and additional annotations are excluded.

The calling convention is the integer subset of the
[x86-64 System V ABI](https://gitlab.com/x86-psABIs/x86-64-ABI).
The caller supplies the stack and uses RDI, RSI, RDX, RCX, R8 and R9 in order.
Use C `_Bool` for Boolean arguments and results. An `Int` result uses RAX.
The full function and ELF export checks run during object emission. See
`BLD-019`, `BLD-030` and `BLD-033`.

## Related Specifications

- `spec/type_system.md`
- `spec/ownership_model.md`
- `spec/region_model.md`
- `spec/static_analysis.md`
- `spec/safety_contract.md`
- `spec/tooling_cli.md`
- `docs/system_profile.md`
- `docs/universeos_convergence.md`
