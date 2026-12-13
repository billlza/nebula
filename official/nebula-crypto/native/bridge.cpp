#include "hash_bytes.hpp"
#include "nebula_crypto_native.h"
#include "secure_memory.hpp"

#include "runtime/nebula_runtime.hpp"

#include "blake3.h"
#include "mbedtls_private_chachapoly.h"
#include "mbedtls_private_sha256.h"

#include <array>
#include <cstdint>
#include <cstring>
#include <exception>
#include <new>
#include <string>
#include <string_view>
#include <utility>

#include "nebula_crypto_system_random.h"

namespace {

using RtBytes = nebula::rt::Bytes;
template <typename T>
using RtResult = nebula::rt::Result<T, std::string>;
using nebula::rt::result_err_ptr;
using nebula::rt::result_is_err;
using nebula::rt::result_ok_ptr;
using nebula::crypto_native::SecretBytesOwner;
using nebula::crypto_native::bytes_to_hex_view;
using nebula::crypto_native::hex_bytes;
using nebula::crypto_native::blake3_bytes;
using nebula::crypto_native::sha3_256_bytes;
using nebula::crypto_native::sha3_512_bytes;
using nebula::crypto_native::secure_zeroize;

template <typename T>
RtResult<T> make_err(std::string message) {
  return nebula::rt::err_result<T>(std::move(message));
}

template <typename T>
RtResult<T> make_ok(T value) {
  return nebula::rt::ok_result(std::move(value));
}

template <std::size_t N>
struct ZeroizingArray {
  std::array<unsigned char, N> bytes = {};

  ~ZeroizingArray() { secure_zeroize(bytes.data(), bytes.size()); }

  unsigned char* data() { return bytes.data(); }
  const unsigned char* data() const { return bytes.data(); }
  std::size_t size() const { return bytes.size(); }
};

struct StringZeroizer {
  explicit StringZeroizer(std::string& text_ref) : text(text_ref) {}
  ~StringZeroizer() {
    if (!text.empty()) {
      secure_zeroize(text.data(), text.size());
    }
  }

  std::string& text;
};

RtResult<RtBytes> export_secret_owner_result(RtResult<SecretBytesOwner> owner_result) {
  if (auto* err = result_err_ptr(owner_result)) {
    return make_err<RtBytes>(*err);
  }
  auto* ok = result_ok_ptr(owner_result);
  if (ok == nullptr) {
    nebula::rt::panic("secret owner result is in an invalid state");
  }
  return make_ok(ok->export_bytes());
}

RtResult<RtBytes> validate_secret_bytes(RtBytes bytes,
                                        std::size_t expected,
                                        std::string_view label) {
  return export_secret_owner_result(
      SecretBytesOwner::adopt_checked(std::move(bytes), expected, label));
}

RtBytes export_secret_bytes_or_panic(RtBytes bytes,
                                     std::size_t expected,
                                     std::string_view label) {
  return SecretBytesOwner::adopt_or_panic(std::move(bytes), expected, label).export_bytes();
}

RtResult<RtBytes> validate_exact_bytes(RtBytes bytes, std::size_t expected, std::string_view label) {
  if (bytes.data.size() != expected) {
    return make_err<RtBytes>(std::string(label) + " must be exactly " + std::to_string(expected) +
                             " bytes");
  }
  return make_ok(std::move(bytes));
}

RtResult<RtBytes> validate_exact_input_bytes(const RtBytes& bytes,
                                             std::size_t expected,
                                             std::string_view label) {
  if (bytes.data.size() != expected) {
    return make_err<RtBytes>(std::string(label) + " must be exactly " + std::to_string(expected) +
                             " bytes");
  }
  return make_ok(bytes);
}

RtBytes require_exact_bytes_or_panic(const RtBytes& bytes, std::size_t expected, std::string_view label) {
  if (bytes.data.size() != expected) {
    nebula::rt::panic("corrupt " + std::string(label) + ": expected " + std::to_string(expected) +
                      " bytes, got " + std::to_string(bytes.data.size()));
  }
  return bytes;
}

RtBytes copy_bytes_or_panic(const std::uint8_t* data, std::size_t len, std::string_view label) {
  try {
    return RtBytes{std::string(reinterpret_cast<const char*>(data), len)};
  } catch (const std::exception& ex) {
    nebula::rt::panic(std::string(label) + " allocation failed: " + ex.what());
  }
}

RtResult<RtBytes> concat_secret_bytes_result(const std::uint8_t* lhs,
                                             std::size_t lhs_len,
                                             const std::uint8_t* rhs,
                                             std::size_t rhs_len,
                                             std::string_view label) {
  try {
    std::string joined;
    joined.reserve(lhs_len + rhs_len);
    joined.append(reinterpret_cast<const char*>(lhs), lhs_len);
    joined.append(reinterpret_cast<const char*>(rhs), rhs_len);
    SecretBytesOwner owner(std::move(joined));
    return make_ok(owner.export_bytes());
  } catch (const std::exception& ex) {
    return make_err<RtBytes>(std::string(label) + " allocation failed: " + ex.what());
  }
}

RtBytes slice_bytes_or_panic(const RtBytes& bytes,
                             std::size_t offset,
                             std::size_t len,
                             std::string_view label) {
  if (offset + len > bytes.data.size()) {
    nebula::rt::panic("corrupt " + std::string(label) + ": slice is out of bounds");
  }
  try {
    return RtBytes{std::string(bytes.data.data() + offset, len)};
  } catch (const std::exception& ex) {
    nebula::rt::panic(std::string(label) + " allocation failed: " + ex.what());
  }
}

RtResult<RtBytes> system_random_bytes(std::int64_t len) {
  if (len < 0) return make_err<RtBytes>("random_bytes len must be non-negative");
  std::string bytes;
  try {
    bytes.assign(static_cast<std::size_t>(len), '\0');
  } catch (const std::exception& ex) {
    return make_err<RtBytes>("random_bytes allocation failed: " + std::string(ex.what()));
  }
  const int error = nebula_crypto_system_random(
      reinterpret_cast<unsigned char*>(bytes.data()), bytes.size());
  if (error != 0) {
    secure_zeroize(bytes);
#if defined(_WIN32)
    return make_err<RtBytes>("BCryptGenRandom failed with status " + std::to_string(error));
#else
    return make_err<RtBytes>("system random generation failed: " + std::string(std::strerror(error)));
#endif
  }
  return make_ok(RtBytes{std::move(bytes)});
}

int hex_nibble(char ch) {
  if (ch >= '0' && ch <= '9') return ch - '0';
  if (ch >= 'a' && ch <= 'f') return 10 + (ch - 'a');
  if (ch >= 'A' && ch <= 'F') return 10 + (ch - 'A');
  return -1;
}

RtResult<RtBytes> hex_to_bytes(std::string_view text) {
  if ((text.size() % 2) != 0) return make_err<RtBytes>("hex text must have even length");
  try {
    std::string out;
    out.resize(text.size() / 2);
    for (std::size_t i = 0; i < text.size(); i += 2) {
      const int hi = hex_nibble(text[i]);
      const int lo = hex_nibble(text[i + 1]);
      if (hi < 0 || lo < 0) return make_err<RtBytes>("hex text contains a non-hex character");
      out[i / 2] = static_cast<char>((hi << 4) | lo);
    }
    return make_ok(RtBytes{std::move(out)});
  } catch (const std::exception& ex) {
    return make_err<RtBytes>("hex decode allocation failed: " + std::string(ex.what()));
  }
}

RtResult<RtBytes> blake3_derive_key_result(std::string_view context,
                                           const RtBytes& material,
                                           std::int64_t out_len) {
  if (out_len < 0) return make_err<RtBytes>("blake3_derive_key out_len must be non-negative");
  try {
    std::string out;
    out.assign(static_cast<std::size_t>(out_len), '\0');
    if (!out.empty()) {
      blake3_hasher hasher;
      blake3_hasher_init_derive_key_raw(&hasher, context.data(), context.size());
      blake3_hasher_update(&hasher, material.data.data(), material.data.size());
      blake3_hasher_finalize(&hasher, reinterpret_cast<std::uint8_t*>(out.data()), out.size());
    }
    return make_ok(RtBytes{std::move(out)});
  } catch (const std::exception& ex) {
    return make_err<RtBytes>("blake3_derive_key allocation failed: " + std::string(ex.what()));
  }
}

RtResult<std::string> hmac_sha256_hex_result(std::string_view key, const RtBytes& data) {
  try {
    // RFC 2104. Stream the message separately from the fixed-size pads.
    ZeroizingArray<64> pad;
    if (key.size() > pad.size()) {
      if (nebula_crypto_sha256_parts(reinterpret_cast<const std::uint8_t*>(key.data()),
                                     key.size(), nullptr, 0, pad.data()) != 0) {
        return make_err<std::string>("hmac_sha256 key digest failed");
      }
    } else if (!key.empty()) {
      std::memcpy(pad.data(), key.data(), key.size());
    }

    for (auto& byte : pad.bytes) byte ^= 0x36U;
    ZeroizingArray<32> inner;
    if (nebula_crypto_sha256_parts(pad.data(), pad.size(),
                                   reinterpret_cast<const std::uint8_t*>(data.data.data()),
                                   data.data.size(), inner.data()) != 0) {
      return make_err<std::string>("hmac_sha256 inner digest failed");
    }

    for (auto& byte : pad.bytes) byte ^= 0x36U ^ 0x5cU;
    ZeroizingArray<32> digest;
    if (nebula_crypto_sha256_parts(pad.data(), pad.size(), inner.data(), inner.size(),
                                   digest.data()) != 0) {
      return make_err<std::string>("hmac_sha256 outer digest failed");
    }
    return make_ok(bytes_to_hex_view(digest.data(), digest.size()));
  } catch (const std::exception& ex) {
    return make_err<std::string>("hmac_sha256 allocation failed: " + std::string(ex.what()));
  }
}

bool constant_time_text_equal(std::string_view lhs, std::string_view rhs) {
  const std::size_t max_len = lhs.size() > rhs.size() ? lhs.size() : rhs.size();
  unsigned char diff = static_cast<unsigned char>(lhs.size() ^ rhs.size());
  for (std::size_t i = 0; i < max_len; ++i) {
    const unsigned char l = i < lhs.size() ? static_cast<unsigned char>(lhs[i]) : 0;
    const unsigned char r = i < rhs.size() ? static_cast<unsigned char>(rhs[i]) : 0;
    diff = static_cast<unsigned char>(diff | (l ^ r));
  }
  return diff == 0;
}

RtResult<RtBytes> chacha20_poly1305_seal_result(const RtBytes& key_bytes,
                                                const RtBytes& nonce_bytes,
                                                const RtBytes& aad,
                                                const RtBytes& plaintext) {
  auto key_owner = SecretBytesOwner::copy_or_panic(
      key_bytes, NEBULA_CRYPTO_CHACHA20_POLY1305_KEY_BYTES, "ChaCha20Poly1305Key");
  auto nonce = validate_exact_input_bytes(
      nonce_bytes, NEBULA_CRYPTO_CHACHA20_POLY1305_NONCE_BYTES, "ChaCha20Poly1305 nonce");
  if (result_is_err(nonce)) {
    return nonce;
  }
  try {
    std::string out;
    out.assign(plaintext.data.size() + NEBULA_CRYPTO_CHACHA20_POLY1305_TAG_BYTES, '\0');
    const auto seal_rc = nebula_crypto_chachapoly_seal(
        reinterpret_cast<const std::uint8_t*>(key_owner.data()),
        reinterpret_cast<const std::uint8_t*>(nonce_bytes.data.data()),
        reinterpret_cast<const std::uint8_t*>(aad.data.data()),
        aad.data.size(),
        reinterpret_cast<const std::uint8_t*>(plaintext.data.data()),
        plaintext.data.size(),
        reinterpret_cast<std::uint8_t*>(out.data()));
    if (seal_rc == NEBULA_CHACHAPOLY_KEY_ERROR) {
      secure_zeroize(out.data(), out.size());
      return make_err<RtBytes>("chacha20_poly1305 setkey failed");
    }
    if (seal_rc != NEBULA_CHACHAPOLY_OK) {
      secure_zeroize(out.data(), out.size());
      return make_err<RtBytes>("chacha20_poly1305 seal failed");
    }
    return make_ok(RtBytes{std::move(out)});
  } catch (const std::exception& ex) {
    return make_err<RtBytes>("chacha20_poly1305 seal allocation failed: " + std::string(ex.what()));
  }
}

RtResult<RtBytes> chacha20_poly1305_open_result(const RtBytes& key_bytes,
                                                const RtBytes& nonce_bytes,
                                                const RtBytes& aad,
                                                const RtBytes& ciphertext) {
  auto key_owner = SecretBytesOwner::copy_or_panic(
      key_bytes, NEBULA_CRYPTO_CHACHA20_POLY1305_KEY_BYTES, "ChaCha20Poly1305Key");
  auto nonce = validate_exact_input_bytes(
      nonce_bytes, NEBULA_CRYPTO_CHACHA20_POLY1305_NONCE_BYTES, "ChaCha20Poly1305 nonce");
  if (result_is_err(nonce)) {
    return nonce;
  }
  if (ciphertext.data.size() < NEBULA_CRYPTO_CHACHA20_POLY1305_TAG_BYTES) {
    return make_err<RtBytes>("ChaCha20Poly1305 ciphertext must be at least 16 bytes");
  }
  const std::size_t body_len =
      ciphertext.data.size() - NEBULA_CRYPTO_CHACHA20_POLY1305_TAG_BYTES;
  try {
    std::string out;
    out.assign(body_len, '\0');
    const auto open_rc = nebula_crypto_chachapoly_open(
        reinterpret_cast<const std::uint8_t*>(key_owner.data()),
        reinterpret_cast<const std::uint8_t*>(nonce_bytes.data.data()),
        reinterpret_cast<const std::uint8_t*>(aad.data.data()),
        aad.data.size(),
        reinterpret_cast<const std::uint8_t*>(ciphertext.data.data()),
        body_len,
        reinterpret_cast<std::uint8_t*>(out.data()));
    if (open_rc == NEBULA_CHACHAPOLY_KEY_ERROR) {
      secure_zeroize(out.data(), out.size());
      return make_err<RtBytes>("chacha20_poly1305 setkey failed");
    }
    if (open_rc == NEBULA_CHACHAPOLY_AUTH_FAILED) {
      secure_zeroize(out.data(), out.size());
      return make_err<RtBytes>("chacha20_poly1305 authentication failed");
    }
    if (open_rc != NEBULA_CHACHAPOLY_OK) {
      secure_zeroize(out.data(), out.size());
      return make_err<RtBytes>("chacha20_poly1305 open failed");
    }
    return make_ok(RtBytes{std::move(out)});
  } catch (const std::exception& ex) {
    return make_err<RtBytes>("chacha20_poly1305 open allocation failed: " + std::string(ex.what()));
  }
}

RtResult<RtBytes> ml_kem_keypair_result() {
  std::uint8_t public_key[NEBULA_CRYPTO_ML_KEM_768_PUBLIC_KEY_BYTES];
  std::uint8_t secret_key[NEBULA_CRYPTO_ML_KEM_768_SECRET_KEY_BYTES];
  if (nebula_crypto_ml_kem_768_keypair(public_key, secret_key) != 0) {
    secure_zeroize(public_key, sizeof(public_key));
    secure_zeroize(secret_key, sizeof(secret_key));
    return make_err<RtBytes>("ml_kem_768 keypair failed");
  }
  auto pair = concat_secret_bytes_result(public_key,
                                         sizeof(public_key),
                                         secret_key,
                                         sizeof(secret_key),
                                         "ml_kem_768 keypair");
  secure_zeroize(public_key, sizeof(public_key));
  secure_zeroize(secret_key, sizeof(secret_key));
  return pair;
}

RtBytes ml_kem_keypair_public_key_or_panic(const RtBytes& pair) {
  require_exact_bytes_or_panic(
      pair,
      NEBULA_CRYPTO_ML_KEM_768_PUBLIC_KEY_BYTES + NEBULA_CRYPTO_ML_KEM_768_SECRET_KEY_BYTES,
      "MlKem768KeyPair");
  return slice_bytes_or_panic(pair, 0, NEBULA_CRYPTO_ML_KEM_768_PUBLIC_KEY_BYTES, "MlKem768PublicKey");
}

RtBytes ml_kem_keypair_secret_key_or_panic(const RtBytes& pair) {
  auto pair_owner = SecretBytesOwner::copy_or_panic(
      pair,
      NEBULA_CRYPTO_ML_KEM_768_PUBLIC_KEY_BYTES + NEBULA_CRYPTO_ML_KEM_768_SECRET_KEY_BYTES,
      "MlKem768KeyPair");
  return pair_owner.export_slice_or_panic(NEBULA_CRYPTO_ML_KEM_768_PUBLIC_KEY_BYTES,
                                          NEBULA_CRYPTO_ML_KEM_768_SECRET_KEY_BYTES,
                                          "MlKem768SecretKey");
}

RtResult<RtBytes> ml_kem_encapsulate_result(const RtBytes& public_key_bytes) {
  require_exact_bytes_or_panic(
      public_key_bytes, NEBULA_CRYPTO_ML_KEM_768_PUBLIC_KEY_BYTES, "MlKem768PublicKey");
  std::uint8_t ciphertext[NEBULA_CRYPTO_ML_KEM_768_CIPHERTEXT_BYTES];
  std::uint8_t shared_secret[NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES];
  const int rc = nebula_crypto_ml_kem_768_encapsulate(
      ciphertext,
      shared_secret,
      reinterpret_cast<const std::uint8_t*>(public_key_bytes.data.data()));
  if (rc != 0) {
    secure_zeroize(ciphertext, sizeof(ciphertext));
    secure_zeroize(shared_secret, sizeof(shared_secret));
    return make_err<RtBytes>("ml_kem_768 encapsulate failed");
  }
  auto envelope = concat_secret_bytes_result(
      ciphertext, sizeof(ciphertext), shared_secret, sizeof(shared_secret), "ml_kem_768 encapsulate");
  secure_zeroize(ciphertext, sizeof(ciphertext));
  secure_zeroize(shared_secret, sizeof(shared_secret));
  return envelope;
}

RtBytes ml_kem_encapsulation_ciphertext_or_panic(const RtBytes& encap) {
  require_exact_bytes_or_panic(
      encap,
      NEBULA_CRYPTO_ML_KEM_768_CIPHERTEXT_BYTES + NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES,
      "MlKem768Encapsulation");
  return slice_bytes_or_panic(encap, 0, NEBULA_CRYPTO_ML_KEM_768_CIPHERTEXT_BYTES, "MlKem768Ciphertext");
}

RtBytes ml_kem_encapsulation_shared_secret_or_panic(const RtBytes& encap) {
  auto encap_owner = SecretBytesOwner::copy_or_panic(
      encap,
      NEBULA_CRYPTO_ML_KEM_768_CIPHERTEXT_BYTES + NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES,
      "MlKem768Encapsulation");
  return encap_owner.export_slice_or_panic(NEBULA_CRYPTO_ML_KEM_768_CIPHERTEXT_BYTES,
                                           NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES,
                                           "MlKem768SharedSecret");
}

RtResult<RtBytes> ml_kem_decapsulate_result(const RtBytes& secret_key_bytes, const RtBytes& ciphertext_bytes) {
  auto secret_key_owner = SecretBytesOwner::copy_or_panic(
      secret_key_bytes, NEBULA_CRYPTO_ML_KEM_768_SECRET_KEY_BYTES, "MlKem768SecretKey");
  require_exact_bytes_or_panic(
      ciphertext_bytes, NEBULA_CRYPTO_ML_KEM_768_CIPHERTEXT_BYTES, "MlKem768Ciphertext");
  std::uint8_t shared_secret[NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES];
  const int rc = nebula_crypto_ml_kem_768_decapsulate(
      shared_secret,
      reinterpret_cast<const std::uint8_t*>(ciphertext_bytes.data.data()),
      reinterpret_cast<const std::uint8_t*>(secret_key_owner.data()));
  if (rc != 0) {
    secure_zeroize(shared_secret, sizeof(shared_secret));
    return make_err<RtBytes>("ml_kem_768 decapsulate failed");
  }
  auto secret_owner = SecretBytesOwner::copy_from_raw_or_panic(
      shared_secret, sizeof(shared_secret), "ml_kem_768 shared secret");
  auto secret = make_ok(secret_owner.export_bytes());
  secure_zeroize(shared_secret, sizeof(shared_secret));
  return secret;
}

RtResult<RtBytes> ml_dsa_keypair_result() {
  std::uint8_t public_key[NEBULA_CRYPTO_ML_DSA_65_PUBLIC_KEY_BYTES];
  std::uint8_t secret_key[NEBULA_CRYPTO_ML_DSA_65_SECRET_KEY_BYTES];
  if (nebula_crypto_ml_dsa_65_keypair(public_key, secret_key) != 0) {
    secure_zeroize(public_key, sizeof(public_key));
    secure_zeroize(secret_key, sizeof(secret_key));
    return make_err<RtBytes>("ml_dsa_65 keypair failed");
  }
  auto pair = concat_secret_bytes_result(public_key,
                                         sizeof(public_key),
                                         secret_key,
                                         sizeof(secret_key),
                                         "ml_dsa_65 keypair");
  secure_zeroize(public_key, sizeof(public_key));
  secure_zeroize(secret_key, sizeof(secret_key));
  return pair;
}

RtBytes ml_dsa_keypair_public_key_or_panic(const RtBytes& pair) {
  require_exact_bytes_or_panic(
      pair,
      NEBULA_CRYPTO_ML_DSA_65_PUBLIC_KEY_BYTES + NEBULA_CRYPTO_ML_DSA_65_SECRET_KEY_BYTES,
      "MlDsa65KeyPair");
  return slice_bytes_or_panic(pair, 0, NEBULA_CRYPTO_ML_DSA_65_PUBLIC_KEY_BYTES, "MlDsa65PublicKey");
}

RtBytes ml_dsa_keypair_secret_key_or_panic(const RtBytes& pair) {
  auto pair_owner = SecretBytesOwner::copy_or_panic(
      pair,
      NEBULA_CRYPTO_ML_DSA_65_PUBLIC_KEY_BYTES + NEBULA_CRYPTO_ML_DSA_65_SECRET_KEY_BYTES,
      "MlDsa65KeyPair");
  return pair_owner.export_slice_or_panic(NEBULA_CRYPTO_ML_DSA_65_PUBLIC_KEY_BYTES,
                                          NEBULA_CRYPTO_ML_DSA_65_SECRET_KEY_BYTES,
                                          "MlDsa65SecretKey");
}

RtResult<RtBytes> ml_dsa_sign_result(const RtBytes& secret_key_bytes, const RtBytes& message) {
  auto secret_key_owner = SecretBytesOwner::copy_or_panic(
      secret_key_bytes, NEBULA_CRYPTO_ML_DSA_65_SECRET_KEY_BYTES, "MlDsa65SecretKey");
  std::uint8_t signature[NEBULA_CRYPTO_ML_DSA_65_SIGNATURE_BYTES];
  std::size_t signature_len = sizeof(signature);
  const int rc = nebula_crypto_ml_dsa_65_sign(
      signature,
      &signature_len,
      reinterpret_cast<const std::uint8_t*>(message.data.data()),
      message.data.size(),
      reinterpret_cast<const std::uint8_t*>(secret_key_owner.data()));
  if (rc != 0) {
    secure_zeroize(signature, sizeof(signature));
    return make_err<RtBytes>("ml_dsa_65 sign failed");
  }
  if (signature_len != sizeof(signature)) {
    secure_zeroize(signature, sizeof(signature));
    return make_err<RtBytes>("ml_dsa_65 sign returned an unexpected signature length");
  }
  auto sig = make_ok(copy_bytes_or_panic(signature, sizeof(signature), "ml_dsa_65 signature"));
  secure_zeroize(signature, sizeof(signature));
  return sig;
}

bool ml_dsa_verify(const RtBytes& public_key, const RtBytes& message, const RtBytes& signature) {
  require_exact_bytes_or_panic(public_key, NEBULA_CRYPTO_ML_DSA_65_PUBLIC_KEY_BYTES, "MlDsa65PublicKey");
  require_exact_bytes_or_panic(signature, NEBULA_CRYPTO_ML_DSA_65_SIGNATURE_BYTES, "MlDsa65Signature");
  return nebula_crypto_ml_dsa_65_verify(reinterpret_cast<const std::uint8_t*>(message.data.data()),
                                        message.data.size(),
                                        reinterpret_cast<const std::uint8_t*>(signature.data.data()),
                                        signature.data.size(),
                                        reinterpret_cast<const std::uint8_t*>(public_key.data.data())) == 0;
}

} // namespace

// Keep the original overloads linkable by existing generated C++.
RtBytes __nebula_crypto_blake3(RtBytes data) { return blake3_bytes(data); }
RtBytes __nebula_crypto_sha3_256(RtBytes data) { return sha3_256_bytes(data); }
RtBytes __nebula_crypto_sha3_512(RtBytes data) { return sha3_512_bytes(data); }
std::string __nebula_crypto_hex(RtBytes data) { return hex_bytes(data); }
RtResult<RtBytes> __nebula_crypto_from_hex(std::string text) { return hex_to_bytes(text); }

RtBytes __nebula_crypto_blake3(const RtBytes& data) { return blake3_bytes(data); }
RtBytes __nebula_crypto_sha3_256(const RtBytes& data) { return sha3_256_bytes(data); }
RtBytes __nebula_crypto_sha3_512(const RtBytes& data) { return sha3_512_bytes(data); }
std::string __nebula_crypto_hex(const RtBytes& data) { return hex_bytes(data); }
RtResult<RtBytes> __nebula_crypto_from_hex(const std::string& text) { return hex_to_bytes(text); }

RtResult<RtBytes> __nebula_crypto_random_bytes(std::int64_t len) {
  return system_random_bytes(len);
}

RtResult<RtBytes> __nebula_crypto_blake3_derive_key(std::string context, RtBytes material, std::int64_t out_len) {
  StringZeroizer wipe_material(material.data);
  return blake3_derive_key_result(context, material, out_len);
}

RtResult<RtBytes> __nebula_crypto_blake3_derive_key(const std::string& context, const RtBytes& material, std::int64_t out_len) {
  return blake3_derive_key_result(context, material, out_len);
}

RtResult<std::string> __nebula_crypto_hmac_sha256_hex(std::string key, RtBytes data) {
  StringZeroizer wipe_key(key);
  StringZeroizer wipe_data(data.data);
  return hmac_sha256_hex_result(key, data);
}

RtResult<std::string> __nebula_crypto_hmac_sha256_hex(const std::string& key, const RtBytes& data) {
  return hmac_sha256_hex_result(key, data);
}

bool __nebula_crypto_constant_time_equal_text(std::string lhs, std::string rhs) {
  StringZeroizer wipe_lhs(lhs);
  StringZeroizer wipe_rhs(rhs);
  return constant_time_text_equal(lhs, rhs);
}

bool __nebula_crypto_constant_time_equal_text(const std::string& lhs, const std::string& rhs) {
  return constant_time_text_equal(lhs, rhs);
}

RtBytes __nebula_crypto_chacha20_poly1305_key_to_bytes(RtBytes self) {
  return export_secret_bytes_or_panic(
      std::move(self), NEBULA_CRYPTO_CHACHA20_POLY1305_KEY_BYTES, "ChaCha20Poly1305Key");
}

RtResult<RtBytes> __nebula_crypto_chacha20_poly1305_key_from_bytes(RtBytes bytes) {
  return validate_secret_bytes(
      std::move(bytes), NEBULA_CRYPTO_CHACHA20_POLY1305_KEY_BYTES, "ChaCha20Poly1305Key");
}

RtResult<RtBytes> __nebula_crypto_chacha20_poly1305_seal(RtBytes key,
                                                          RtBytes nonce,
                                                          RtBytes aad,
                                                          RtBytes plaintext) {
  StringZeroizer wipe_key(key.data);
  StringZeroizer wipe_plaintext(plaintext.data);
  return chacha20_poly1305_seal_result(key, nonce, aad, plaintext);
}

RtResult<RtBytes> __nebula_crypto_chacha20_poly1305_seal(const RtBytes& key, const RtBytes& nonce, const RtBytes& aad, const RtBytes& plaintext) {
  return chacha20_poly1305_seal_result(key, nonce, aad, plaintext);
}

RtResult<RtBytes> __nebula_crypto_chacha20_poly1305_open(RtBytes key,
                                                          RtBytes nonce,
                                                          RtBytes aad,
                                                          RtBytes ciphertext) {
  StringZeroizer wipe_key(key.data);
  return chacha20_poly1305_open_result(key, nonce, aad, ciphertext);
}

RtResult<RtBytes> __nebula_crypto_chacha20_poly1305_open(const RtBytes& key, const RtBytes& nonce, const RtBytes& aad, const RtBytes& ciphertext) {
  return chacha20_poly1305_open_result(key, nonce, aad, ciphertext);
}

RtResult<RtBytes> __nebula_crypto_ml_kem_768_keypair() {
  return ml_kem_keypair_result();
}

RtBytes __nebula_crypto_ml_kem_768_keypair_to_bytes(RtBytes self) {
  return export_secret_bytes_or_panic(
      std::move(self),
      NEBULA_CRYPTO_ML_KEM_768_PUBLIC_KEY_BYTES + NEBULA_CRYPTO_ML_KEM_768_SECRET_KEY_BYTES,
      "MlKem768KeyPair");
}

RtResult<RtBytes> __nebula_crypto_ml_kem_768_keypair_from_bytes(RtBytes bytes) {
  return validate_secret_bytes(
      std::move(bytes),
      NEBULA_CRYPTO_ML_KEM_768_PUBLIC_KEY_BYTES + NEBULA_CRYPTO_ML_KEM_768_SECRET_KEY_BYTES,
      "MlKem768KeyPair");
}

RtBytes __nebula_crypto_ml_kem_768_keypair_public_key(RtBytes self) {
  StringZeroizer wipe_self(self.data);
  return ml_kem_keypair_public_key_or_panic(self);
}

RtBytes __nebula_crypto_ml_kem_768_keypair_public_key(const RtBytes& self) {
  return ml_kem_keypair_public_key_or_panic(self);
}

RtBytes __nebula_crypto_ml_kem_768_keypair_secret_key(RtBytes self) {
  StringZeroizer wipe_self(self.data);
  return ml_kem_keypair_secret_key_or_panic(self);
}

RtBytes __nebula_crypto_ml_kem_768_keypair_secret_key(const RtBytes& self) {
  return ml_kem_keypair_secret_key_or_panic(self);
}

RtBytes __nebula_crypto_ml_kem_768_public_key_to_bytes(RtBytes self) {
  return self;
}

RtResult<RtBytes> __nebula_crypto_ml_kem_768_public_key_from_bytes(RtBytes bytes) {
  return validate_exact_bytes(std::move(bytes),
                              NEBULA_CRYPTO_ML_KEM_768_PUBLIC_KEY_BYTES,
                              "MlKem768PublicKey");
}

RtBytes __nebula_crypto_ml_kem_768_secret_key_to_bytes(RtBytes self) {
  return export_secret_bytes_or_panic(
      std::move(self), NEBULA_CRYPTO_ML_KEM_768_SECRET_KEY_BYTES, "MlKem768SecretKey");
}

RtResult<RtBytes> __nebula_crypto_ml_kem_768_secret_key_from_bytes(RtBytes bytes) {
  return validate_secret_bytes(
      std::move(bytes), NEBULA_CRYPTO_ML_KEM_768_SECRET_KEY_BYTES, "MlKem768SecretKey");
}

RtBytes __nebula_crypto_ml_kem_768_ciphertext_to_bytes(RtBytes self) {
  return self;
}

RtResult<RtBytes> __nebula_crypto_ml_kem_768_ciphertext_from_bytes(RtBytes bytes) {
  return validate_exact_bytes(std::move(bytes),
                              NEBULA_CRYPTO_ML_KEM_768_CIPHERTEXT_BYTES,
                              "MlKem768Ciphertext");
}

RtBytes __nebula_crypto_ml_kem_768_shared_secret_to_bytes(RtBytes self) {
  return export_secret_bytes_or_panic(
      std::move(self), NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES, "MlKem768SharedSecret");
}

RtResult<RtBytes> __nebula_crypto_ml_kem_768_shared_secret_from_bytes(RtBytes bytes) {
  return validate_secret_bytes(
      std::move(bytes), NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES, "MlKem768SharedSecret");
}

bool __nebula_crypto_ml_kem_768_shared_secret_equal(RtBytes self, RtBytes other) {
  auto lhs = SecretBytesOwner::adopt_or_panic(
      std::move(self), NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES, "MlKem768SharedSecret");
  auto rhs = SecretBytesOwner::adopt_or_panic(
      std::move(other), NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES, "MlKem768SharedSecret");
  return lhs.constant_time_equal(rhs);
}

RtResult<RtBytes> __nebula_crypto_ml_kem_768_encapsulate(RtBytes public_key) {
  return ml_kem_encapsulate_result(public_key);
}

RtResult<RtBytes> __nebula_crypto_ml_kem_768_encapsulate(const RtBytes& public_key) {
  return ml_kem_encapsulate_result(public_key);
}

RtBytes __nebula_crypto_ml_kem_768_encapsulation_to_bytes(RtBytes self) {
  return export_secret_bytes_or_panic(
      std::move(self),
      NEBULA_CRYPTO_ML_KEM_768_CIPHERTEXT_BYTES + NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES,
      "MlKem768Encapsulation");
}

RtResult<RtBytes> __nebula_crypto_ml_kem_768_encapsulation_from_bytes(RtBytes bytes) {
  return validate_secret_bytes(
      std::move(bytes),
      NEBULA_CRYPTO_ML_KEM_768_CIPHERTEXT_BYTES + NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES,
      "MlKem768Encapsulation");
}

RtBytes __nebula_crypto_ml_kem_768_encapsulation_ciphertext(RtBytes self) {
  StringZeroizer wipe_self(self.data);
  return ml_kem_encapsulation_ciphertext_or_panic(self);
}

RtBytes __nebula_crypto_ml_kem_768_encapsulation_ciphertext(const RtBytes& self) {
  return ml_kem_encapsulation_ciphertext_or_panic(self);
}

RtBytes __nebula_crypto_ml_kem_768_encapsulation_shared_secret(RtBytes self) {
  StringZeroizer wipe_self(self.data);
  return ml_kem_encapsulation_shared_secret_or_panic(self);
}

RtBytes __nebula_crypto_ml_kem_768_encapsulation_shared_secret(const RtBytes& self) {
  return ml_kem_encapsulation_shared_secret_or_panic(self);
}

RtResult<RtBytes> __nebula_crypto_ml_kem_768_decapsulate(RtBytes secret_key, RtBytes ciphertext) {
  StringZeroizer wipe_secret_key(secret_key.data);
  return ml_kem_decapsulate_result(secret_key, ciphertext);
}

RtResult<RtBytes> __nebula_crypto_ml_kem_768_decapsulate(const RtBytes& secret_key, const RtBytes& ciphertext) {
  return ml_kem_decapsulate_result(secret_key, ciphertext);
}

RtResult<RtBytes> __nebula_crypto_ml_dsa_65_keypair() {
  return ml_dsa_keypair_result();
}

RtBytes __nebula_crypto_ml_dsa_65_keypair_to_bytes(RtBytes self) {
  return export_secret_bytes_or_panic(
      std::move(self),
      NEBULA_CRYPTO_ML_DSA_65_PUBLIC_KEY_BYTES + NEBULA_CRYPTO_ML_DSA_65_SECRET_KEY_BYTES,
      "MlDsa65KeyPair");
}

RtResult<RtBytes> __nebula_crypto_ml_dsa_65_keypair_from_bytes(RtBytes bytes) {
  return validate_secret_bytes(
      std::move(bytes),
      NEBULA_CRYPTO_ML_DSA_65_PUBLIC_KEY_BYTES + NEBULA_CRYPTO_ML_DSA_65_SECRET_KEY_BYTES,
      "MlDsa65KeyPair");
}

RtBytes __nebula_crypto_ml_dsa_65_keypair_public_key(RtBytes self) {
  StringZeroizer wipe_self(self.data);
  return ml_dsa_keypair_public_key_or_panic(self);
}

RtBytes __nebula_crypto_ml_dsa_65_keypair_public_key(const RtBytes& self) {
  return ml_dsa_keypair_public_key_or_panic(self);
}

RtBytes __nebula_crypto_ml_dsa_65_keypair_secret_key(RtBytes self) {
  StringZeroizer wipe_self(self.data);
  return ml_dsa_keypair_secret_key_or_panic(self);
}

RtBytes __nebula_crypto_ml_dsa_65_keypair_secret_key(const RtBytes& self) {
  return ml_dsa_keypair_secret_key_or_panic(self);
}

RtBytes __nebula_crypto_ml_dsa_65_public_key_to_bytes(RtBytes self) {
  return self;
}

RtResult<RtBytes> __nebula_crypto_ml_dsa_65_public_key_from_bytes(RtBytes bytes) {
  return validate_exact_bytes(std::move(bytes),
                              NEBULA_CRYPTO_ML_DSA_65_PUBLIC_KEY_BYTES,
                              "MlDsa65PublicKey");
}

RtBytes __nebula_crypto_ml_dsa_65_secret_key_to_bytes(RtBytes self) {
  return export_secret_bytes_or_panic(
      std::move(self), NEBULA_CRYPTO_ML_DSA_65_SECRET_KEY_BYTES, "MlDsa65SecretKey");
}

RtResult<RtBytes> __nebula_crypto_ml_dsa_65_secret_key_from_bytes(RtBytes bytes) {
  return validate_secret_bytes(
      std::move(bytes), NEBULA_CRYPTO_ML_DSA_65_SECRET_KEY_BYTES, "MlDsa65SecretKey");
}

RtBytes __nebula_crypto_ml_dsa_65_signature_to_bytes(RtBytes self) {
  return self;
}

RtResult<RtBytes> __nebula_crypto_ml_dsa_65_signature_from_bytes(RtBytes bytes) {
  return validate_exact_bytes(std::move(bytes),
                              NEBULA_CRYPTO_ML_DSA_65_SIGNATURE_BYTES,
                              "MlDsa65Signature");
}

RtResult<RtBytes> __nebula_crypto_ml_dsa_65_sign(RtBytes secret_key, RtBytes message) {
  StringZeroizer wipe_secret_key(secret_key.data);
  return ml_dsa_sign_result(secret_key, message);
}

RtResult<RtBytes> __nebula_crypto_ml_dsa_65_sign(const RtBytes& secret_key, const RtBytes& message) {
  return ml_dsa_sign_result(secret_key, message);
}

bool __nebula_crypto_ml_dsa_65_verify(RtBytes public_key, RtBytes message, RtBytes signature) {
  return ml_dsa_verify(public_key, message, signature);
}

bool __nebula_crypto_ml_dsa_65_verify(const RtBytes& public_key, const RtBytes& message, const RtBytes& signature) {
  return ml_dsa_verify(public_key, message, signature);
}
