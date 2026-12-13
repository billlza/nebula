#ifndef NEBULA_CRYPTO_PRIVATE_CHACHAPOLY_H
#define NEBULA_CRYPTO_PRIVATE_CHACHAPOLY_H

#include "nebula_crypto_native.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
  NEBULA_CHACHAPOLY_OK,
  NEBULA_CHACHAPOLY_KEY_ERROR,
  NEBULA_CHACHAPOLY_AUTH_FAILED,
  NEBULA_CHACHAPOLY_ERROR
} nebula_chachapoly_status;

/* The tag immediately follows the ciphertext. body_len excludes the tag. */
nebula_chachapoly_status nebula_crypto_chachapoly_seal(
    const uint8_t key[NEBULA_CRYPTO_CHACHA20_POLY1305_KEY_BYTES],
    const uint8_t nonce[NEBULA_CRYPTO_CHACHA20_POLY1305_NONCE_BYTES],
    const uint8_t* aad, size_t aad_len, const uint8_t* plaintext, size_t body_len,
    uint8_t* ciphertext_and_tag);

nebula_chachapoly_status nebula_crypto_chachapoly_open(
    const uint8_t key[NEBULA_CRYPTO_CHACHA20_POLY1305_KEY_BYTES],
    const uint8_t nonce[NEBULA_CRYPTO_CHACHA20_POLY1305_NONCE_BYTES],
    const uint8_t* aad, size_t aad_len, const uint8_t* ciphertext_and_tag, size_t body_len,
    uint8_t* plaintext);

#ifdef __cplusplus
}
#endif

#endif
