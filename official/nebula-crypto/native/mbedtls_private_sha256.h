#ifndef NEBULA_CRYPTO_MBEDTLS_PRIVATE_SHA256_H
#define NEBULA_CRYPTO_MBEDTLS_PRIVATE_SHA256_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

int nebula_crypto_sha256_parts(const uint8_t *first, size_t first_len, const uint8_t *second,
                               size_t second_len, uint8_t digest[32]);

#ifdef __cplusplus
}
#endif

#endif
