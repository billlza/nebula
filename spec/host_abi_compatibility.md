# Host dispatch v1 compatibility

[ABI-050](../tests/cases/abi/ABI-050-host-v1-history/case.toml) checks the
experimental [host dispatch protocol](host_dispatch.md) against compiler
revision `f222a632dda6a36a1199c3e035d465fadfccc52e`. The caller, callback
provider and Nebula adapter compile separately. A compiler change that updates
both ends of a lookup can pass a same-version test while breaking existing
hosts. The frozen header and adapter let each end meet its historical peer.

To run retained binaries or a compiler from an earlier signed release,
see [binary replay](released_abi.md). ABI-050 rebuilds the historical
sources. ABI-070 is the same-build control for the replay tool.

## What the test checks

The [host](../tests/cases/abi/ABI-050-host-v1-history/host.c) checks the
status values, field types, native sizes, alignments, offsets and prototypes
of the descriptor, callbacks and helpers. It uses an independent spelling of
the key for package `kit-Z`, module `io.v1`, interface `Meter`, method
`sample_Z` and consumer `read_Z`. A byte after the key checks the explicit
length. A wrong version, null key, extra byte or function pointer width
larger by 2³² must fail lookup.

The [provider](../tests/cases/abi/ABI-050-host-v1-history/provider.c) checks
the sequence of retain, mark, sample and release. Each successful pair calls
the generated helper and a typed entry copied from the lookup slot. The
calls exercise both Boolean values, a signed integer outside exact binary64
precision and a binary64 value distinguishable from its binary32 rounding.
A missing output must fail before retain. Refusing retain must leave the
output unchanged with no method or release call.

## Compatibility matrix

The [driver](../tests/cases/abi/ABI-050-host-v1-history/verify.py) builds
four shared libraries. Each speaks protocol version 1.

- **Frozen** uses the historical adapter and adds 1 to the sample.
- **Current** reorders requirements, renames receiver parameters and adds 2.
- **Swapped** exchanges the consumer's `Float` and `Bool` argument positions.
- **Quota** changes the unused `quota` callback result from `Float` to `Int`.

The returned increment identifies the loaded compatible library. Both
incompatible changes preserve the key length and table width. The test
distinguishes failure to find the typed entry from rejection of a provider
by a matching entry. Both must return `NBL_HOST_ABI_MISMATCH`, preserve the
output and leave the provider untouched.

| Caller header | Provider header | Compatible library | Rejected library and reason |
| --- | --- | --- | --- |
| Frozen | Frozen | Frozen, Current | Swapped and Quota, entry |
| Current | Current | Current, Frozen | |
| Frozen | Current | Frozen, Current | |
| Current | Frozen | Current, Frozen | |
| Swapped | Frozen | Swapped | Frozen, entry |
| Quota | Quota | Quota | Frozen, entry |
| Frozen | Quota | | Frozen and Current, provider |
| Quota | Frozen | | Quota, provider |

Each row links once and runs the same executable beside each listed library.
The first pass pairs a C11 caller with a C++20 provider. The second reverses
the languages. Together they exercise 34 fresh processes. The loader uses an
adjacent DLL on Windows, `@executable_path` on macOS and `$ORIGIN` on Linux.

## Running and reproducing the historical fixture

From the repository root with a built compiler, run the following command.
Use `build/nebula.exe` on Windows.

```sh
python3 -W error tests/run.py --suite abi --filter 'ABI-050-*' \
  --binary build/nebula --fail-on-skip --report text
```

The [contract workflow](../.github/workflows/contract-tests.yml) discovers
the case on Linux x86-64, Windows x86-64 (MSYS2 CLANG64), and macOS arm64
and x86-64. Each run recompiles the historical code for the local target.
Coverage excludes loading archived release binaries, moving binaries across
targets, private C++ layouts and freestanding code. The separate
[scalar v1 checks](abi_compatibility.md) cover the scalar export table.

The [historical fixture](../tests/cases/abi/ABI-050-host-v1-history/v1)
contains the input, full generated C header and a standalone extract of the
generated C++ adapter. The extract retains the receiver, method definitions,
consumer, wire types, entry, slot and lookup. It includes only the necessary
standard headers and three definitions from the historical runtime. The
driver verifies SHA-256 after converting CRLF to LF for those three files.
Current output is checked by compilation and execution.

To reproduce the extract, set `BASELINE_SOURCE` to a separate LF checkout
of the revision above and `BASELINE` to the compiler built there. These line
ranges refer only to that revision and input. From this checkout with LF
line endings, run the following commands.

```sh
set -eu
v1=tests/cases/abi/ABI-050-host-v1-history/v1
out=$(mktemp -d "${TMPDIR:-/tmp}/nebula-host-v1.XXXXXXXX")
cp "$v1/kit-Z.nb" "$out/kit-Z.nb"
"$BASELINE" build "$out/kit-Z.nb" --profile deep --mode release \
  --warnings-as-errors --emit sharedlib --panic unwind --out-dir "$out"
cmp "$v1/kit-Z.h" "$out/kit-Z.h"
{
  printf '#include <exception>\n#include <new>\n'
  sed -n '5p;8p;10,12p;15p' "$out/kit-Z.cpp"
  echo 'namespace nebula::rt {'
  sed -n '65,73p;5439,5443p;5490,5496p' "$BASELINE_SOURCE/runtime/nebula_runtime.hpp"
  sed -n '37,57p;68,176p' "$out/kit-Z.cpp"
} > "$out/adapter.cpp"
cmp "$v1/adapter.cpp" "$out/adapter.cpp"
```

Keep the historical inputs and checks when adding a new protocol version.
Give the new version its own independent fixture and compatibility matrix.
