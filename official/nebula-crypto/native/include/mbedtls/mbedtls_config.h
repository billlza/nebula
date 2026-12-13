#ifndef NEBULA_CRYPTO_MBEDTLS_CONFIG_H
#define NEBULA_CRYPTO_MBEDTLS_CONFIG_H

/* Only the built-in TF-PSA-Crypto AEAD and SHA-256 drivers are compiled into this package. */
#define TF_PSA_CRYPTO_CONFIG_VERSION 0x01000000
#define MBEDTLS_PSA_CRYPTO_C
/* No PSA core or DRBG is linked. The AEAD boundary takes a key and nonce
 * from its caller and has no random-number callback. */
#define MBEDTLS_PSA_CRYPTO_EXTERNAL_RNG
#define PSA_WANT_ALG_SHA_256 1
#define PSA_WANT_KEY_TYPE_CHACHA20 1
#define PSA_WANT_ALG_CHACHA20_POLY1305 1

#endif
