#pragma once

#include "nebula_crypto_native.h"
#include "runtime/nebula_runtime.hpp"

#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <utility>

namespace nebula::crypto_native {

template <std::size_t Size, auto Digest>
inline rt::Bytes digest_bytes(const rt::Bytes& input) {
  std::string digest;
  digest.resize_and_overwrite(Size, [&input](char* out, std::size_t) noexcept {
    Digest(reinterpret_cast<const std::uint8_t*>(input.data.data()), input.data.size(),
           reinterpret_cast<std::uint8_t*>(out));
    return Size;
  });
  return rt::Bytes{std::move(digest)};
}

inline rt::Bytes blake3_bytes(const rt::Bytes& input) {
  return digest_bytes<NEBULA_CRYPTO_BLAKE3_BYTES, nebula_crypto_blake3_digest>(input);
}

inline rt::Bytes sha3_256_bytes(const rt::Bytes& input) {
  return digest_bytes<NEBULA_CRYPTO_SHA3_256_BYTES, nebula_crypto_sha3_256_digest>(input);
}

inline rt::Bytes sha3_512_bytes(const rt::Bytes& input) {
  return digest_bytes<NEBULA_CRYPTO_SHA3_512_BYTES, nebula_crypto_sha3_512_digest>(input);
}

inline std::string bytes_to_hex_view(const unsigned char* data, std::size_t len) {
  std::string out;
  if (len > out.max_size() / 2) throw std::length_error("hex output exceeds string capacity");
  out.resize_and_overwrite(len * 2, [data, len](char* dst, std::size_t) noexcept {
    const auto digit = [](unsigned nibble) {
      return static_cast<char>('0' + nibble + (nibble > 9 ? 'a' - '0' - 10 : 0));
    };
    for (std::size_t i = 0; i < len; ++i) {
      dst[i * 2] = digit(data[i] >> 4);
      dst[i * 2 + 1] = digit(data[i] & 15);
    }
    return len * 2;
  });
  return out;
}

inline std::string hex_bytes(const rt::Bytes& input) {
  return bytes_to_hex_view(reinterpret_cast<const unsigned char*>(input.data.data()),
                           input.data.size());
}

} // namespace nebula::crypto_native
