# Third-Party Components

## BLAKE3 1.8.9

- Upstream: https://github.com/BLAKE3-team/BLAKE3
- Commit: `3d2992d47ca48a023da9f20dd458d1dadc3ab895`
- License: `Apache-2.0`, `Apache-2.0 WITH LLVM-exception` or `CC0-1.0`
- Vendored files:
  - `native/vendor/blake3/blake3.c`
  - `native/vendor/blake3/blake3_dispatch.c`
  - `native/vendor/blake3/blake3_portable.c`
  - `native/vendor/blake3/blake3_neon.c`
  - `native/vendor/blake3/blake3.h`
  - `native/vendor/blake3/blake3_impl.h`
  - `native/vendor/blake3/blake3_avx2.c`
- SHA256:
  - `blake3.c`: `b118ddf7cf9e6e5ef3fded72dcb1acf9dfdc4ea923cbe4605900ad6ee9afe1af`
  - `blake3_dispatch.c`: `134f21550138c0af6312925c988aeee35df287e4119e8ad1d206fccdb2238fe3`
  - `blake3_portable.c`: `2bc25b0dad67b4329d0b49cfa075ab2b0d04e424addbddc4e9c389c52a192524`
  - `blake3_neon.c`: `6d0a45272f1c04c9f19a8934dc6d21dbf4bda37a219381e836b90a0bc14e7f08`
  - `blake3.h`: `46d19744aa113945880479fbbb7405e60f0be6ab6a64cc9a7f516206a97bbeea`
  - `blake3_impl.h`: `712f9bcdf926572751e4ce869e4c57c560cf9fcf4192989a04a2dda853f47c1a`
  - `blake3_avx2.c`: `9694f0d39edcac2c40bd8b1797ebea0dbb3ff11f23ad8d2144ada2189725c655`

The hashes cover the checked-in files. The import trims trailing whitespace in
blake3_impl.h, blake3_neon.c and blake3_avx2.c. LICENSE_A2LLVM omits one final
blank line.

The upstream dispatcher uses AVX2 for parallel chunks on capable x86-64 hosts.
Only the separate AVX2 translation unit requests the extra instructions.
Serial compression stays portable. ARM64 keeps the upstream NEON path. The
dispatcher translation unit keeps the upstream subtree width assertion in
release builds.

## liboqs portable subset

- [liboqs 0.17.0](https://github.com/open-quantum-safe/liboqs/releases/tag/0.17.0)
  at commit `53cad902c0e2b9104de2497c0cf2c86d1f6a2b83`
- liboqs uses MIT. The license is in `native/vendor/oqs_mini/LICENSE.txt`.
- The portable ML-KEM-768 and ML-DSA-65 implementations and their integration
  layers use `Apache-2.0 OR ISC OR MIT` as indicated in the upstream files.
- The plain 64-bit and serial four-way XKCP code retains its public-domain notices.

Under `native/vendor/oqs_mini`, the two algorithm trees come from
`src/kem/ml_kem/mlkem-native_ml-kem-768_ref` and
`src/sig/ml_dsa/mldsa-native_ml-dsa-65_ref`. SHA-3, SHAKE, their four-way
counterparts and the FIPS 202 shims come from `src/common`. Nebula supplies the
host interface in `compat.c` and the local common, random, umbrella and
configuration headers under `include/oqs`. The package selects the parameter
sets in `native/include/mlkem_native_config.h` and
`native/include/mldsa_native_config.h`. Compile-time checks keep the public
key, secret key, shared secret, ciphertext and signature sizes in sync.

The SHA-3 translation unit includes the selected plain 64-bit XKCP
implementation header so liboqs can use its full-block absorb loop.
The wrapper reconciles the two names liboqs 0.17.0 uses for the dispatch
pointer in this build. The upstream source files remain byte-for-byte intact.

The native bridge and the liboqs adapter share
`native/include/nebula_crypto_system_random.h`. It uses `arc4random_buf` on
macOS, `getrandom` on Linux and the system-preferred `BCryptGenRandom` provider
for the experimental Windows build. A provider failure ends the request.
The liboqs callback cannot return an error and terminates the process on
failure. Windows aligned allocations use the matching CRT deallocator.

The `notices/` directory preserves the notices for the previous liboqs 0.13.0
algorithm sources. The current providers carry their own SPDX declarations.

## ChaCha20-Poly1305 and SHA-256

This package uses the built-in TF-PSA-Crypto 1.3.0 driver from
[Mbed TLS 4.3.0](https://github.com/Mbed-TLS/mbedtls/releases/tag/mbedtls-4.3.0)
at commit `eafb4a72592addfd5ba1326caad2f3e9adef49ad`. The release archive
`mbedtls-4.3.0.tar.bz2` has SHA-256
`1c87cba094cb40f097ebe0eba440a74939b71dab4e1d0d566bc90749ff381d18`.
The license is `Apache-2.0 OR GPL-2.0-or-later` in `native/vendor/mbedtls/LICENSE`.

The subset contains ChaCha20, Poly1305, their authenticated-encryption driver,
SHA-256, and the required platform and constant-time helpers. The SHA-256
header and implementation are unmodified copies of
`tf-psa-crypto/drivers/builtin/include/mbedtls/private/sha256.h` and
`tf-psa-crypto/drivers/builtin/src/sha256.c` in the release archive.
The adapters in `native/mbedtls_private_chachapoly.c` and
`native/mbedtls_private_sha256.c` prefix the exported driver symbols so the
package can link with `nebula-tls` or run independently. The SHA-256 driver
uses ARM instructions when the compilation target guarantees those instructions.
