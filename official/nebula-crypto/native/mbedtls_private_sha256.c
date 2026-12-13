#include "mbedtls_private_prefix.h"
#include "mbedtls_private_sha256.h"

#define TF_PSA_CRYPTO_CONFIG_FILE "mbedtls/mbedtls_config.h"
/* Select the ARM instruction path only when it is part of the target ABI. */
#if defined(__aarch64__) && defined(__ARM_FEATURE_SHA2) && defined(__ARM_FEATURE_CRYPTO)
#define MBEDTLS_SHA256_USE_ARMV8_A_CRYPTO_ONLY
#endif
#include "vendor/mbedtls/library/sha256.c"

int nebula_crypto_sha256_parts(const uint8_t *first, size_t first_len, const uint8_t *second,
                               size_t second_len, uint8_t digest[32]) {
  if (digest == NULL)
    return -1;
  const uint64_t max_bytes = UINT64_MAX / 8;
  if ((first_len != 0 && first == NULL) || (second_len != 0 && second == NULL) ||
      first_len > max_bytes || second_len > max_bytes - first_len) {
    mbedtls_platform_zeroize(digest, 32);
    return -1;
  }
  mbedtls_sha256_context ctx;
  mbedtls_sha256_init(&ctx);
  int rc = mbedtls_sha256_starts(&ctx, 0);
  if (rc == 0 && first_len != 0)
    rc = mbedtls_sha256_update(&ctx, first, first_len);
  if (rc == 0 && second_len != 0)
    rc = mbedtls_sha256_update(&ctx, second, second_len);
  if (rc == 0)
    rc = mbedtls_sha256_finish(&ctx, digest);
  mbedtls_sha256_free(&ctx);
  if (rc != 0)
    mbedtls_platform_zeroize(digest, 32);
  return rc;
}
