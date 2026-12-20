# Hosted C ABI compatibility checks

[ABI-030](../tests/cases/abi/ABI-030-frozen-v1/case.toml) checks the
[hosted scalar v1 protocol](interop_c_abi.md) against compiler revision
`18eb7df302401c717d42901344a86e3ec2b8534d`. Generating both sides with the
compiler under test could hide a coordinated change to the same lookup key.
This case keeps an independent copy of each side of the boundary.

## What crosses the boundary

The [consumer](../tests/cases/abi/ABI-030-frozen-v1/consumer.c) builds as C11
and C++20. Both check the exact direct prototypes, lookup and bind signatures,
and function pointer types in the table. They call direct exports and typed
slots with a signed integer outside the exact range of binary64, a double
distinguishable from its nearest binary32 value, both Boolean values and a
ten-argument function that also uses the stack. A no-argument `Void` export
exercises the C prototype `void (*)(void)`.

The package `kit-Z` exports `io.v1.mix_Z`. Its direct symbol is
`nebula_kit_Z_io_v1_mix_Z` and the package lookup is `nbl_abi_kitZ2dZ5a_lookup`.
The host passes the exact byte count of a key followed by a nonzero byte.
It also requires rejection of a wrong version, null key, extra byte,
wrong pointer width, reversed argument types and a module renamed to
`io_v1` with the same normalized direct name.

## Compatibility matrix

The [driver](../tests/cases/abi/ABI-030-frozen-v1/verify.py) runs each row
in both languages. The fixture's `revision()` returns 1 or 2 to identify the
loaded image. Both images speak protocol version 1.

| Host header | Library | Expected result |
| --- | --- | --- |
| Frozen | Historical shared | Bind and call the five original exports |
| Frozen | Current shared | Same executable binds despite an added export |
| Frozen | Current static | Same host object links and calls the current archive |
| Current, original exports | Current shared | Bind and call the original exports |
| Current, original exports | Historical shared | Same executable works with the historical implementation |
| Current, extended | Current shared | Bind and call all six exports |
| Current, extended | Historical shared | Same executable loads, binding fails and all six pointers retain their values |

The extended host uses the added function only through the table so the
dynamic loader can still load the older library. Each shared host is linked
once. The loader finds the adjacent DLL on Windows, uses `@executable_path`
on macOS and `$ORIGIN` on Linux. The test makes no assumption about member
offsets, declaration order or the spelling of private C++ symbols in new builds.

Run from the repository root with a built compiler.

```sh
python3 -W error tests/run.py --suite abi --filter 'ABI-030-*' \
  --binary build/nebula --fail-on-skip --report text
```

Use `build/nebula.exe` on Windows. The existing
[contract matrix](../.github/workflows/contract-tests.yml) discovers this
case on Linux x86-64, Windows x86-64 (MSYS2 CLANG64) and macOS x86-64 and
arm64. Each run rebuilds native code for one target. The test does not verify
loading an archived release binary, crossing architectures or operating systems,
or compatibility of C++ object layouts or freestanding code.

## Reproducing the snapshot

The [v1 directory](../tests/cases/abi/ABI-030-frozen-v1/v1) contains the input
and the header emitted by the pinned revision. The provider retains the three
required standard includes and the generated function declarations, bodies,
wrappers, slots and lookup implementation. The unused runtime preamble and
final blank line are omitted so the historical provider compiles independently
of current runtime headers. The driver pins the SHA-256 of all three files
after normalizing CRLF to LF. It never compares new code generation as text.

For an independent replay, build the revision above in a separate checkout.
Set `BASELINE` to that compiler's absolute path. From a checkout with this
test and LF line endings, use an empty output directory.

```sh
set -eu
v1=tests/cases/abi/ABI-030-frozen-v1/v1
out=$(mktemp -d "${TMPDIR:-/tmp}/nebula-v1.XXXXXXXX")
cp "$v1/kit-Z.nb" "$out/kit-Z.nb"
"$BASELINE" build "$out/kit-Z.nb" --mode release --profile deep \
  --warnings-as-errors --emit sharedlib --out-dir "$out"
cmp "$v1/kit-Z.h" "$out/kit-Z.h"
sed -n -e '/^#include <algorithm>$/p' -e '/^#include <cstdint>$/p' \
  -e '/^#include <string_view>$/p' -e '/^auto __nebula_fn_/,$p' \
  "$out/kit-Z.cpp" | sed '$d' > "$out/provider.cpp"
cmp "$v1/provider.cpp" "$out/provider.cpp"
```

Preserve this snapshot when adding another protocol version. Add a separate
fixture for the new version and keep the v1 compatibility checks running.
