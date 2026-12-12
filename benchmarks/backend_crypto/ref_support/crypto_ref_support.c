#include "crypto_ref_support.h"

#include "mbedtls_private_chachapoly.h"

#include <string.h>

int backend_crypto_ref_chacha20_poly1305_seal(
    uint8_t* out,
    size_t out_capacity,
    size_t* out_len,
    const uint8_t key[NEBULA_CRYPTO_CHACHA20_POLY1305_KEY_BYTES],
    const uint8_t nonce[NEBULA_CRYPTO_CHACHA20_POLY1305_NONCE_BYTES],
    const uint8_t* aad,
    size_t aad_len,
    const uint8_t* plaintext,
    size_t plaintext_len) {
  if (out_len == NULL) return -1;
  *out_len = 0;
  if (out == NULL || key == NULL || nonce == NULL || plaintext == NULL ||
      (aad == NULL && aad_len != 0)) {
    return -1;
  }
  if (out_capacity < NEBULA_CRYPTO_CHACHA20_POLY1305_TAG_BYTES ||
      plaintext_len > out_capacity - NEBULA_CRYPTO_CHACHA20_POLY1305_TAG_BYTES) {
    return -2;
  }

  const nebula_chachapoly_status status =
      nebula_crypto_chachapoly_seal(key, nonce, aad, aad_len, plaintext, plaintext_len, out);
  if (status != NEBULA_CHACHAPOLY_OK) {
    memset(out, 0, plaintext_len + NEBULA_CRYPTO_CHACHA20_POLY1305_TAG_BYTES);
    return -(int)status;
  }
  *out_len = plaintext_len + NEBULA_CRYPTO_CHACHA20_POLY1305_TAG_BYTES;
  return 0;
}

int backend_crypto_ref_chacha20_poly1305_open(
    uint8_t* out,
    size_t out_capacity,
    size_t* out_len,
    const uint8_t key[NEBULA_CRYPTO_CHACHA20_POLY1305_KEY_BYTES],
    const uint8_t nonce[NEBULA_CRYPTO_CHACHA20_POLY1305_NONCE_BYTES],
    const uint8_t* aad,
    size_t aad_len,
    const uint8_t* ciphertext,
    size_t ciphertext_len) {
  if (out_len == NULL) return -1;
  *out_len = 0;
  if (out == NULL || key == NULL || nonce == NULL || ciphertext == NULL ||
      (aad == NULL && aad_len != 0)) {
    return -1;
  }
  if (ciphertext_len < NEBULA_CRYPTO_CHACHA20_POLY1305_TAG_BYTES) {
    return -2;
  }

  size_t plaintext_len = ciphertext_len - NEBULA_CRYPTO_CHACHA20_POLY1305_TAG_BYTES;
  if (out_capacity < plaintext_len) {
    return -3;
  }

  const nebula_chachapoly_status status =
      nebula_crypto_chachapoly_open(key, nonce, aad, aad_len, ciphertext, plaintext_len, out);
  if (status != NEBULA_CHACHAPOLY_OK) {
    memset(out, 0, plaintext_len);
    return -(int)status;
  }
  *out_len = plaintext_len;
  return 0;
}
