# Standalone WebAssembly modules

Experimental. Build an import-free [WebAssembly Core 1](https://www.w3.org/TR/wasm-core-1/)
module from checked Nebula code. The compiler reads its typed intermediate representation
and ownership decisions directly. It does not invoke a C++ compiler, linker or Wasm assembler
for this output. Building the Nebula compiler itself still requires C++.

## Try a pricing rule

From the source checkout, compile the [example](../examples/wasm_pricing/pricing.nb)
and run it with Node.js. The installed compiler accepts the same command.

```sh
build/nebula build examples/wasm_pricing/pricing.nb --emit wasm -o build/price.wasm
node examples/wasm_pricing/price.mjs build/price.wasm 3 5000 member
```

The module returns 13500 cents. The caller validates nonnegative inputs.
Members receive a 10% discount on subtotals of at least 10000 cents.
Integer division rounds the discount toward zero. A subtotal outside
signed 64-bit range traps.

## Interface

The compiler exports the local names of root-package functions marked
`@export @abi_c`. These annotations reuse Nebula's checked scalar export
declarations. A WebAssembly function does not expose a native C symbol,
header or versioned ABI table. Duplicate export names fail the build.
Only reachable helpers are compiled. No helper is exported implicitly.

| Nebula | Wasm | JavaScript |
| --- | --- | --- |
| Int | i64 | BigInt in signed 64-bit range |
| Bool | i32 | 0 or 1 |
| Float | f64 | Number |
| Void | no result | undefined |

Validate ranges before converting host values. JavaScript WebAssembly calls
narrow integer inputs to the requested width before the module sees them.
A noncanonical i32 Boolean traps. Signed integer addition, subtraction and
multiplication trap on overflow. Division and remainder trap on zero and
on the signed minimum divided by -1. Logical operands short-circuit.

The supported subset includes scalar locals, assignment, calls, branches,
`while`, range `for`, `break`, `continue` and return. The module has no
imports, memory, tables, startup function or WASI dependencies. References,
native sources, external calls, strings, aggregates, async, generics and
the hosted standard library are outside this subset. Limit recursion and
work in the caller. A module can loop indefinitely or exhaust the engine's
stack even without imports.

## Private enums and pattern matching

A helper may construct, return and match a non-generic enum when every
variant carries no data. Its tag is an internal integer. Direct enum
parameters and results remain outside the export ABI. A variant with a
payload excludes the entire enum, even when only its empty tag is used.

A match expression evaluates its subject once. Arms are tested in source
order. A guard runs only after its pattern succeeds, and the first accepted
arm supplies the result. Boolean patterns, payload-free variants, wildcards,
nested matches and scalar return values are supported. The [backend tests](../tests/wasm/match.nb) exercise nested dispatch,
short-circuited guards, and the branch depths of loops containing matches.

## Build and failure behavior

`--emit wasm` selects `wasm32-unknown-unknown`, strict regions, no bundled
standard library and trap policy. Conflicting targets, hosted profiles,
other panic policies and `--emit-cpp` are rejected. The compiler limits
module size to 16 MiB and reachable functions to 8192. The backend reports
unsupported code with `NBL-BE-WASM` and output failures with
`NBL-CLI-WASM-OUTPUT`. It never retries with hosted code generation.

Use a caller-controlled output directory with one writer. Specify a
`.wasm` path or let the compiler choose one under `--out-dir`. The writer
stages a complete file and rejects output symlinks and existing files
without the Core 1 header. A failed build can leave an earlier module at
the path. Check the exit status before consuming it. This single-file
output does not participate in hosted executable reuse or `nebula run`.

[BLD-031](../tests/cases/build/BLD-031-direct-wasm/verify.py) checks the
binary contract and rejection paths. `node tests/wasm/execute.mjs` compiles,
validates and runs the modules, including arithmetic boundary cases.
