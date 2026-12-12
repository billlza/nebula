#include "nebula_crypto_native.h"

#include <oqs/sha3.h>

#include "mlkem/mlkem_native.h"
#include "mldsa/mldsa_native.h"

_Static_assert(MLK_CONFIG_PARAMETER_SET == 768 && MLD_CONFIG_PARAMETER_SET == 65,
               "unexpected ML-KEM or ML-DSA parameter set");
_Static_assert(MLKEM768_PUBLICKEYBYTES == NEBULA_CRYPTO_ML_KEM_768_PUBLIC_KEY_BYTES &&
                   MLKEM768_SECRETKEYBYTES == NEBULA_CRYPTO_ML_KEM_768_SECRET_KEY_BYTES &&
                   MLKEM768_CIPHERTEXTBYTES == NEBULA_CRYPTO_ML_KEM_768_CIPHERTEXT_BYTES &&
                   MLKEM768_SYMBYTES == NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES,
               "ML-KEM buffer sizes must agree with the native interface");
_Static_assert(MLDSA65_PUBLICKEYBYTES == NEBULA_CRYPTO_ML_DSA_65_PUBLIC_KEY_BYTES &&
                   MLDSA65_SECRETKEYBYTES == NEBULA_CRYPTO_ML_DSA_65_SECRET_KEY_BYTES &&
                   MLDSA65_BYTES == NEBULA_CRYPTO_ML_DSA_65_SIGNATURE_BYTES,
               "ML-DSA buffer sizes must agree with the native interface");

// liboqs normalizes provider errors and checks the signature length before
// calling the fixed-size ML-DSA API. Use the upstream integration entry points.
extern int PQCP_MLKEM_NATIVE_MLKEM768_C_keypair_oqs(uint8_t *, uint8_t *);
extern int PQCP_MLKEM_NATIVE_MLKEM768_C_enc_oqs(uint8_t *, uint8_t *, const uint8_t *);
extern int PQCP_MLKEM_NATIVE_MLKEM768_C_dec_oqs(uint8_t *, const uint8_t *, const uint8_t *);
extern int PQCP_MLDSA_NATIVE_MLDSA65_C_keypair_oqs(uint8_t *, uint8_t *);
extern int PQCP_MLDSA_NATIVE_MLDSA65_C_signature_oqs(
    uint8_t *, size_t *, const uint8_t *, size_t, const uint8_t *, size_t, const uint8_t *);
extern int PQCP_MLDSA_NATIVE_MLDSA65_C_verify_oqs(
    const uint8_t *, size_t, const uint8_t *, size_t, const uint8_t *, size_t, const uint8_t *);

void nebula_crypto_sha3_256_digest(const uint8_t *input,
                                   size_t input_len,
                                   uint8_t out[NEBULA_CRYPTO_SHA3_256_BYTES]) {
  OQS_SHA3_sha3_256(out, input, input_len);
}

void nebula_crypto_sha3_512_digest(const uint8_t *input,
                                   size_t input_len,
                                   uint8_t out[NEBULA_CRYPTO_SHA3_512_BYTES]) {
  OQS_SHA3_sha3_512(out, input, input_len);
}

int nebula_crypto_ml_kem_768_keypair(uint8_t *public_key, uint8_t *secret_key) {
  return PQCP_MLKEM_NATIVE_MLKEM768_C_keypair_oqs(public_key, secret_key);
}

int nebula_crypto_ml_kem_768_encapsulate(uint8_t *ciphertext,
                                         uint8_t *shared_secret,
                                         const uint8_t *public_key) {
  return PQCP_MLKEM_NATIVE_MLKEM768_C_enc_oqs(ciphertext, shared_secret, public_key);
}

int nebula_crypto_ml_kem_768_decapsulate(uint8_t *shared_secret,
                                         const uint8_t *ciphertext,
                                         const uint8_t *secret_key) {
  return PQCP_MLKEM_NATIVE_MLKEM768_C_dec_oqs(shared_secret, ciphertext, secret_key);
}

int nebula_crypto_ml_dsa_65_keypair(uint8_t *public_key, uint8_t *secret_key) {
  return PQCP_MLDSA_NATIVE_MLDSA65_C_keypair_oqs(public_key, secret_key);
}

int nebula_crypto_ml_dsa_65_sign(uint8_t *signature,
                                 size_t *signature_len,
                                 const uint8_t *message,
                                 size_t message_len,
                                 const uint8_t *secret_key) {
  return PQCP_MLDSA_NATIVE_MLDSA65_C_signature_oqs(signature, signature_len, message, message_len, NULL, 0, secret_key);
}

int nebula_crypto_ml_dsa_65_verify(const uint8_t *message,
                                   size_t message_len,
                                   const uint8_t *signature,
                                   size_t signature_len,
                                   const uint8_t *public_key) {
  return PQCP_MLDSA_NATIVE_MLDSA65_C_verify_oqs(signature, signature_len, message, message_len, NULL, 0, public_key);
}
