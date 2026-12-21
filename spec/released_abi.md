# Hosted v1 binary replay

This experimental check covers [host dispatch v1](host_dispatch.md) on the
four release targets. It does not change the support matrix. Run each target
on its own platform and retain one JSON report per target. Record emulation
or translation separately.

| Target | Compiler archive suffix | Shared library |
| --- | --- | --- |
| `darwin-arm64` | `darwin-arm64.tar.gz` | `libkit-Z.dylib` |
| `darwin-x86_64` | `darwin-x86_64.tar.gz` | `libkit-Z.dylib` |
| `linux-x86_64` | `linux-x86_64.tar.gz` | `libkit-Z.so` |
| `windows-x86_64` | `windows-x86_64.zip` | `kit-Z.dll` |

The [verifier](../scripts/verify_released_abi.py) uses the
[ABI-050 host and provider](host_abi_compatibility.md). The C11 caller uses
a C++20 provider and the C++20 caller uses a C11 provider. Each executable
runs unchanged beside each library in a fresh process. The caller checks
the lookup key, layout, signatures, rejection paths, retain and release
sequence and exact results for both Boolean inputs. The revision is the
integer the adapter adds to the sample. The two libraries must return
different increments. These markers distinguish what the loader executed.
They carry no compiler version information.

Use a trusted checkout, current compiler built from it, Clang toolchain
and PATH. The target must match the current compiler, staged libraries and
hosts. The verifier checks thin Mach-O, x86-64 ELF and PE32+ images. It
requires the platform loader and compatible system runtimes. On an Apple
silicon machine testing a translated Intel compiler, also configure its
C++ driver to target x86-64. On Windows use MSYS2 CLANG64 and pass
`--binary build/nebula.exe`. Failure to stage, verify, compile, link or
execute stops the run. Only a complete matrix produces a JSON report.

## Retained library and optional retained hosts

This mode executes native code. Use only trusted previous builds with
independently retained SHA-256 pins. A digest computed from a newly
received file cannot establish its origin. Use canonical paths to regular
files, each with one link. The verifier copies the bytes to private storage
and checks their pins there, leaving the supplied files untouched.

```sh
python3 -W error scripts/verify_released_abi.py --binary build/nebula retained \
  --target "$TARGET" --revision 1 \
  --library "$LIBRARY" "$LIBRARY_SHA256" \
  --c11-host "$C11_HOST" "$C11_SHA256" \
  --cpp20-host "$CPP20_HOST" "$CPP20_SHA256" > retained.json
```

For saved ABI-050 outputs use revision 1 for `work/frozen` or revision 2
for `work/current`. Use the corresponding `c11-frozen-frozen.exe` and
`c++20-frozen-frozen.exe` pair or the `current-current` pair. The verifier
builds the other revision with today's compiler. A complete run has eight
host and library combinations. Omitting both host options runs only the
four combinations using fresh callers and records the prior hosts as
absent. Preserve the original build receipt with this report. Retained
local binaries alone establish neither publication nor a version change.

## Earlier release compiler

Obtain the published archive digest, source commit for the release tag,
and a trusted Sigstore root independently. Keep the root outside the
release directory. Use the release archive for the selected target,
`SHA256SUMS.txt`, `SHA256SUMS.txt.intoto.jsonl` and the corresponding
`nebula-v<VERSION>-<TARGET>.provenance.intoto.jsonl` from the same release.
The version must be an earlier numeric major.minor.patch than `VERSION`.

```sh
python3 -W error scripts/verify_released_abi.py --binary build/nebula release \
  --target "$TARGET" --directory "$RELEASE_DIR" --version "$OLD_VERSION" \
  --source-commit "$TAG_COMMIT" --archive-sha256 "$PUBLISHED_SHA256" \
  --trusted-root "$TRUSTED_ROOT" > release.json
```

The [artifact checks](../scripts/abi_artifacts.py) require canonical
checksums and use the GitHub CLI's offline bundle and trusted root options
for both the archive and the checksums. Each attestation must verify for
the repository in `RELEASE_REPOSITORY`, the
[release workflow](../.github/workflows/release.yml), the version tag,
the given commit and the staged subject digest. Preserve evidence of
publication separately. A workflow attestation alone cannot show that
publication completed.

Only after verification does the script unpack the compiler with its own
runtime headers, check its version and build the pinned v1 source. Both
libraries and both sets of callers are newly compiled. This mode requires
a release supporting this protocol and the relevant CLI flags. An absent
release or a compiler predating the feature leaves this check outstanding.

## Same-build control

[ABI-070](../tests/cases/abi/ABI-070-binary-replay/case.toml) exercises
the same swap with both revisions built by the current compiler. The
contract suite discovers this case without release files or network
access. It provides no evidence about earlier releases.

```sh
python3 -W error tests/run.py --suite abi --filter 'ABI-070-*' \
  --binary build/nebula --fail-on-skip --report text
python3 -W error -m unittest discover -s tests/release -p test_released_abi.py
```
