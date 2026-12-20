# C ABI Interop

The [compatibility matrix](abi_compatibility.md) exercises this scalar API
with a pinned historical header and implementation in both directions.
[Host dispatch](host_dispatch.md) provides a separate versioned entry for
external interface providers. A scalar v1 table has no provider entries.

Nebula's first interop priority is a narrow, explicit C ABI surface for mixed-language systems.

## Current contract

- Importing host code continues to use `extern fn`.
- Exporting Nebula code uses function-level markers:
  - `@export`
  - `@abi_c`
- Library builds are driven through:
  - `nebula build <target> --emit staticlib`
  - `nebula build <target> --emit sharedlib`

## First ABI-safe subset

Only top-level non-generic functions are exportable in the current slice.

Exported parameters and results can be `Int`, `Float` or `Bool`. Functions can
also return `Void`. A named `Void` parameter is rejected with `NBL-T131`.

Rejected from the public C ABI:
- `String`
- `struct`
- `enum`
- `Result`
- callable types
- `ref` parameters
- generic exported functions
- `extern fn` declarations marked as exports

## Generated surface

- The C ABI does not expose Nebula's internal C++ symbol names.
- Codegen emits stable `extern "C"` wrapper functions with readable qualified names:
  - `nebula_<package>_<module>_<name>`
  - when adjacent qualified segments normalize to the same text, duplicate segments are collapsed
- `build --emit staticlib|sharedlib` also emits a C header next to the library artifact.
- Raw single-file library builds are supported; in that case the generated header stem comes from
  the source file stem.
- When `-o/--out` or `--out-dir` is used, the generated header is emitted next to the selected
  library artifact.
- Library builds export only the current root package's explicitly annotated functions.
  Dependency-package `@export @abi_c` functions are not re-exported transitively.

## Hosted v1 function tables

A C11 or C++ host can bind the root package's scalar exports through one stable
lookup symbol. Both static and shared library builds provide the direct functions
and the lookup entry. The generated header builds a typed function table in the
host. Its struct layout stays local to that header. Across separately compiled
libraries the contract consists of the lookup signature, exact keys and the
platform C calling convention for each scalar function.

For a single file named `calculator.nb`, the implementation can use a
[dynamic interface](dynamic_interfaces.md) and owned aggregates internally.
The [calculator fixture](../tests/cases/abi/ABI-020-versioned-c-table/calculator.nb)
exports `compute(Int, Bool) -> Int`. A host can call it with the generated header.

```c
#include "calculator.h"

int main(void) {
  nbl_abi_calculator_v1 api;
  if (!nbl_abi_calculator_bind_v1(&api)) return 1;
  return api.nebula_calculator_compute(7, true) == 42 ? 0 : 2;
}
```

With that fixture and `host.c` in one directory, compile each side independently.

```sh
nebula build calculator.nb --emit staticlib --out-dir out
clang -std=c11 -Iout -c host.c -o host.o
clang++ host.o out/libcalculator.a -o host
./host
```

### Binding and compatibility

- For package `P`, the header defines `nbl_abi_P_v1` and a
  `static inline bool nbl_abi_P_bind_v1(nbl_abi_P_v1 *out)` helper. Each
  member has the same name and C signature as its direct export. The helper
  resolves the header's entire set into a temporary. Null output or a failed
  lookup returns `false` and leaves the caller's table untouched. A successful
  call replaces the table. The caller must synchronize any shared updates.
- An old host can bind to a v1 library with extra exports, reordered declarations,
  renamed parameters or replacement method bodies. Removing an expected export
  or changing its identity, parameter types, order of unlike types or result type
  fails binding. A host built with a newer header requires every export that
  header lists. A library predating the lookup entry will fail to link or load.
  Direct function calls bypass the binding check.
- The library must remain loaded while using any returned slot or function
  pointer. Rebind after replacing the library. The host and library must use the
  same platform C ABI, including function pointer representation and calling
  convention. This protocol does not authenticate a library or check behavior.
- A table entry prevents exceptions from unwinding into the C caller. An
  escaping exception under `--panic unwind` invokes `std::terminate`. Existing
  direct exports retain their previous calling behavior. Report recoverable
  errors through a documented scalar result.

### Lookup protocol

The prefix `P` is the encoded package name. Encode each name as UTF-8 bytes,
preserving ASCII letters and digits except uppercase `Z`. Replace every other
byte, including `Z`, with `Z` and its two lowercase hexadecimal digits.
Packages `mixed-name` and `mixed_name` therefore use `mixedZ2dname` and
`mixedZ5fname`. A raw file uses its source stem as the package.

```c
const void *nbl_abi_P_lookup(uint32_t version, const char *key,
                             uint64_t size, uint64_t width);
```

- Version 1 uses a byte key of the form
  `public_name:encoded_module.encoded_function(arg1,arg2)->result` without spaces.
  The public name is the direct C symbol. The two original names use the same
  byte encoding as the package. This distinguishes identities that normalize to
  the same direct symbol. Type codes are `i64`, `f64`, `bool` and result-only
  `void`. An empty parameter list is `()`. The calculator key is
  `nebula_calculator_compute:calculator.compute(i64,bool)->i64`.
- Pass the number of readable key bytes excluding the string terminator as
  `size`, and the size of the exact C function pointer as `width`. A null key,
  unsupported version, mismatched length, width or key returns a null pointer.
- A match returns the address of a read-only object holding a function pointer
  of the requested C type. The helper copies that object into the matching
  member with `memcpy`. Never cast the returned object address to a function
  pointer, write through it or free it. Only bind a trusted library.
- A build with no root exports produces `NBL-CLI-CABI-NOEXPORT`. Colliding
  direct export names in the same library produce `NBL-CLI-CABI-CONFLICT`.
  These failures prevent publishing an empty or ambiguous table.

`ABI-004` and `ABI-005` exercise build rejection. `ABI-020` checks the C11
lookup prototype and scalar calls. `ABI-021` runs one linked C host against six
independently built libraries. `ABI-022` checks distinct package names, a native
overload and the non-unwinding table entry. `CHK-382` rejects a named `Void`
parameter. The v1 contract covers hosted scalar functions only. Native C++ object
layouts, dynamic values, system profiles and freestanding interfaces remain
outside its scope.

[ABI-023](../tests/cases/abi/ABI-023-scoring/case.toml) builds a two-package
scoring library. Its [Nebula entry point](../tests/cases/abi/ABI-023-scoring/score.nb)
uses a borrowed record, dynamic dispatch and guarded nested field patterns.
The [C11 host](../tests/cases/abi/ABI-023-scoring/consumer.c) binds the v1 table
and checks five outcomes. Only scalars cross the public boundary.

## Mixed-language positioning

- **C++**: direct consumer of the generated header and library.
- **Rust**: directional path through C ABI bindings, not Rust ABI.
- **Swift**: directional path through the generated C header/module import path, not Swift ABI.
- **JavaScript**: directional path through Node-API/FFI wrappers or a process boundary.

Until richer ABI-safe types exist, complex objects should stay behind host-owned handles or process
boundaries rather than crossing the ABI directly.
