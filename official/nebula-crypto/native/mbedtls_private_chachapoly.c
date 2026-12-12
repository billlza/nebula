#include "mbedtls_private_prefix.h"

/* Keep the pinned TF-PSA-Crypto driver and its internal types in this unit. */
#define TF_PSA_CRYPTO_CONFIG_FILE "mbedtls/mbedtls_config.h"
#include "vendor/mbedtls/library/platform_util.c"
#include "vendor/mbedtls/library/constant_time.c"
#include "vendor/mbedtls/library/chacha20.c"
#include "vendor/mbedtls/library/chacha20_neon.c"
#include "vendor/mbedtls/library/poly1305.c"
#include "vendor/mbedtls/library/chachapoly.c"

#include "mbedtls_private_chachapoly.h"

nebula_chachapoly_status nebula_crypto_chachapoly_seal(
    const uint8_t key[NEBULA_CRYPTO_CHACHA20_POLY1305_KEY_BYTES],
    const uint8_t nonce[NEBULA_CRYPTO_CHACHA20_POLY1305_NONCE_BYTES],
    const uint8_t* aad, size_t aad_len, const uint8_t* plaintext, size_t body_len,
    uint8_t* ciphertext_and_tag) {
  mbedtls_chachapoly_context ctx;
  mbedtls_chachapoly_init(&ctx);
  nebula_chachapoly_status status = NEBULA_CHACHAPOLY_KEY_ERROR;
  if (mbedtls_chachapoly_setkey(&ctx, key) == 0) {
    const int rc = mbedtls_chachapoly_encrypt_and_tag(
        &ctx, body_len, nonce, aad, aad_len, plaintext, ciphertext_and_tag,
        ciphertext_and_tag + body_len);
    status = rc == 0 ? NEBULA_CHACHAPOLY_OK : NEBULA_CHACHAPOLY_ERROR;
  }
  mbedtls_chachapoly_free(&ctx);
  return status;
}

nebula_chachapoly_status nebula_crypto_chachapoly_open(
    const uint8_t key[NEBULA_CRYPTO_CHACHA20_POLY1305_KEY_BYTES],
    const uint8_t nonce[NEBULA_CRYPTO_CHACHA20_POLY1305_NONCE_BYTES],
    const uint8_t* aad, size_t aad_len, const uint8_t* ciphertext_and_tag, size_t body_len,
    uint8_t* plaintext) {
  mbedtls_chachapoly_context ctx;
  mbedtls_chachapoly_init(&ctx);
  nebula_chachapoly_status status = NEBULA_CHACHAPOLY_KEY_ERROR;
  if (mbedtls_chachapoly_setkey(&ctx, key) == 0) {
    const int rc = mbedtls_chachapoly_auth_decrypt(
        &ctx, body_len, nonce, aad, aad_len, ciphertext_and_tag + body_len,
        ciphertext_and_tag, plaintext);
    status = rc == 0 ? NEBULA_CHACHAPOLY_OK : NEBULA_CHACHAPOLY_ERROR;
    if (rc == MBEDTLS_ERR_CHACHAPOLY_AUTH_FAILED) status = NEBULA_CHACHAPOLY_AUTH_FAILED;
  }
  mbedtls_chachapoly_free(&ctx);
  return status;
}
