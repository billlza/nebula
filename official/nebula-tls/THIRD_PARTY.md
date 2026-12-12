# Third-Party Components

## Mbed TLS 4.3.0 and TF-PSA-Crypto 1.3.0

The [official Mbed TLS release](https://github.com/Mbed-TLS/mbedtls/releases/tag/mbedtls-4.3.0)
includes the TF-PSA-Crypto sources and generated headers used by this package.

- Release commit `eafb4a72592addfd5ba1326caad2f3e9adef49ad`
- Source archive [`mbedtls-4.3.0.tar.bz2`](https://github.com/Mbed-TLS/mbedtls/releases/download/mbedtls-4.3.0/mbedtls-4.3.0.tar.bz2)
- Archive SHA-256 `1c87cba094cb40f097ebe0eba440a74939b71dab4e1d0d566bc90749ff381d18`
- Both projects use `Apache-2.0 OR GPL-2.0-or-later`. See
  `native/vendor/mbedtls/LICENSE` and `native/vendor/mbedtls/tf-psa-crypto/LICENSE`.

The files under `native/vendor/mbedtls` preserve the release paths and bytes,
except for a final blank line removed from `library/ssl_debug_helpers_generated.c`.
The native manifest selects the TLS and X.509 sources, PSA core and required drivers,
including both upstream configuration checks. The experimental Windows build
enables `MBEDTLS_PLATFORM_C` and compiles the upstream
`tf-psa-crypto/platform/platform.c` for platform functions. A generated dispatch header includes
`drivers/pqcp/include/tf-psa-crypto/private/mldsa.h` unconditionally. This profile
does not compile the ML-DSA driver.

The package supplies its TLS and cryptography settings in
`native/include/mbedtls/mbedtls_config.h` and `native/include/psa/crypto_config.h`.
The TLS 1.2 and 1.3 clients and listeners share the PSA random generator and
thread-safe key store. The TLS profile uses ephemeral key exchange and AES-128-GCM.

## Default trust anchors

- Mozilla CA certificate bundle, distributed via curl CA extract
  - source page: [https://curl.se/docs/caextract.html](https://curl.se/docs/caextract.html)
  - pinned source asset: `https://curl.se/ca/cacert-2026-12-03.pem`
  - local source copy: `native/vendor/cacert.pem`
  - upstream license: MPL 2.0
  - pinned SHA256: `e356a5219f234da64b8589947e3a6f1ed9fc0906358c8d354d804bf3c0ff2f12`

Default-root refresh discipline:

1. Replace `native/vendor/cacert.pem` with the newly pinned curl/Mozilla extract.
2. Update the `pinned source asset` line above if the upstream asset name changed.
3. Run `python3 scripts/sync_tls_root_bundle.py --write` from the repo root.
4. Re-run `python3 scripts/sync_tls_root_bundle.py --check` and the TLS contract tests before merge.
