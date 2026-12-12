#include "crypto_ref_support.h"

#include <stdio.h>
#include <string.h>

int main(void) {
  uint8_t key[32], nonce[12], aad[8];
  for (size_t i = 0; i < sizeof(key); ++i) key[i] = (uint8_t)i;
  for (size_t i = 0; i < sizeof(nonce); ++i) nonce[i] = (uint8_t)(0x10 + i);
  for (size_t i = 0; i < sizeof(aad); ++i) aad[i] = (uint8_t)(0xa0 + i);
  static const uint8_t message[] = "nebula-post-quantum-channel";
  static const uint8_t expected[] = {
    0x30, 0xaf, 0x27, 0x72, 0x6a, 0x78, 0xeb, 0x19, 0x74, 0xb5, 0x47, 0x4e, 0xa8, 0xde, 0xd4,
    0x1b, 0x0e, 0x13, 0x98, 0x04, 0xe7, 0xaa, 0xb7, 0x1a, 0xec, 0xf6, 0xdb, 0xca, 0xa6, 0xd2,
    0xe2, 0xce, 0x76, 0xa4, 0xb8, 0x95, 0xc0, 0x3b, 0x5e, 0xe7, 0x2d, 0x09, 0xba,
  };
  uint8_t packet[sizeof(expected)];
  uint8_t decoded[sizeof(message) - 1];
  size_t n = sizeof(packet);
  if (backend_crypto_ref_chacha20_poly1305_seal(packet, sizeof(packet) - 1, &n, key, nonce,
                                                aad, sizeof(aad), message, sizeof(decoded)) == 0 ||
      n != 0)
    return 1;
  if (backend_crypto_ref_chacha20_poly1305_seal(packet, sizeof(packet), &n, key, nonce,
                                                aad, sizeof(aad), message, sizeof(decoded)) != 0 ||
      n != sizeof(expected) || memcmp(packet, expected, n) != 0)
    return 2;
  if (backend_crypto_ref_chacha20_poly1305_open(decoded, sizeof(decoded), &n, key, nonce,
                                                aad, sizeof(aad), packet, sizeof(packet)) != 0 ||
      n != sizeof(decoded) || memcmp(decoded, message, n) != 0)
    return 3;
  packet[sizeof(packet) - 1] ^= 1;
  if (backend_crypto_ref_chacha20_poly1305_open(decoded, sizeof(decoded), &n, key, nonce,
                                                aad, sizeof(aad), packet, sizeof(packet)) == 0 ||
      n != 0)
    return 4;
  for (size_t i = 0; i < sizeof(decoded); ++i)
    if (decoded[i] != 0) return 5;
  puts("crypto-reference-contract-ok");
  return 0;
}
