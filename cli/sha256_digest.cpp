#include "cli/artifact_digest.hpp"
#include "cli/sha256_blocks.hpp"

#include <algorithm>
#include <cstring>
#include <limits>
#include <stdexcept>

namespace nebula::cli {
namespace {

#if !defined(__APPLE__)
constexpr std::uint32_t kRoundConstants[64] = {
  0x428a2f98U, 0x71374491U, 0xb5c0fbcfU, 0xe9b5dba5U, 0x3956c25bU, 0x59f111f1U, 0x923f82a4U,
  0xab1c5ed5U, 0xd807aa98U, 0x12835b01U, 0x243185beU, 0x550c7dc3U, 0x72be5d74U, 0x80deb1feU,
  0x9bdc06a7U, 0xc19bf174U, 0xe49b69c1U, 0xefbe4786U, 0x0fc19dc6U, 0x240ca1ccU, 0x2de92c6fU,
  0x4a7484aaU, 0x5cb0a9dcU, 0x76f988daU, 0x983e5152U, 0xa831c66dU, 0xb00327c8U, 0xbf597fc7U,
  0xc6e00bf3U, 0xd5a79147U, 0x06ca6351U, 0x14292967U, 0x27b70a85U, 0x2e1b2138U, 0x4d2c6dfcU,
  0x53380d13U, 0x650a7354U, 0x766a0abbU, 0x81c2c92eU, 0x92722c85U, 0xa2bfe8a1U, 0xa81a664bU,
  0xc24b8b70U, 0xc76c51a3U, 0xd192e819U, 0xd6990624U, 0xf40e3585U, 0x106aa070U, 0x19a4c116U,
  0x1e376c08U, 0x2748774cU, 0x34b0bcb5U, 0x391c0cb3U, 0x4ed8aa4aU, 0x5b9cca4fU, 0x682e6ff3U,
  0x748f82eeU, 0x78a5636fU, 0x84c87814U, 0x8cc70208U, 0x90befffaU, 0xa4506cebU, 0xbef9a3f7U,
  0xc67178f2U,
};

#if defined(_MSC_VER)
#define NEBULA_SHA256_FORCE_INLINE __forceinline
#elif defined(__clang__) || defined(__GNUC__)
#define NEBULA_SHA256_FORCE_INLINE inline __attribute__((always_inline))
#else
#define NEBULA_SHA256_FORCE_INLINE inline
#endif

// These primitives execute hundreds of times per input block. Keeping them
// inline is important even in diagnostic builds, where provenance hashing must
// not dominate every compiler invocation.
NEBULA_SHA256_FORCE_INLINE constexpr std::uint32_t rotate_right(std::uint32_t value,
                                                                unsigned amount) {
  return (value >> amount) | (value << (32U - amount));
}

NEBULA_SHA256_FORCE_INLINE std::uint32_t read_be32(const std::uint8_t *bytes) {
  return (static_cast<std::uint32_t>(bytes[0]) << 24U) |
         (static_cast<std::uint32_t>(bytes[1]) << 16U) |
         (static_cast<std::uint32_t>(bytes[2]) << 8U) | static_cast<std::uint32_t>(bytes[3]);
}

#undef NEBULA_SHA256_FORCE_INLINE

#endif

char hex_digit(unsigned value) {
  constexpr char kDigits[] = "0123456789abcdef";
  return kDigits[value & 0x0fU];
}

} // namespace

#if defined(__APPLE__)
Sha256Digest::Sha256Digest() {
  if (CC_SHA256_Init(&context_) != 1)
    throw std::runtime_error("could not initialize SHA-256");
}
#else
Sha256Digest::Sha256Digest() = default;

void Sha256Digest::process_block(const std::uint8_t *block) {
  std::uint32_t words[64]{};
  for (std::size_t index = 0U; index < 16U; ++index)
    words[index] = read_be32(block + index * 4U);
  for (std::size_t index = 16U; index < 64U; ++index) {
    const std::uint32_t s0 = rotate_right(words[index - 15U], 7U) ^
                             rotate_right(words[index - 15U], 18U) ^ (words[index - 15U] >> 3U);
    const std::uint32_t s1 = rotate_right(words[index - 2U], 17U) ^
                             rotate_right(words[index - 2U], 19U) ^ (words[index - 2U] >> 10U);
    words[index] = words[index - 16U] + s0 + words[index - 7U] + s1;
  }

  std::uint32_t a = state_[0];
  std::uint32_t b = state_[1];
  std::uint32_t c = state_[2];
  std::uint32_t d = state_[3];
  std::uint32_t e = state_[4];
  std::uint32_t f = state_[5];
  std::uint32_t g = state_[6];
  std::uint32_t h = state_[7];

  for (std::size_t index = 0U; index < 64U; ++index) {
    const std::uint32_t sigma1 = rotate_right(e, 6U) ^ rotate_right(e, 11U) ^ rotate_right(e, 25U);
    const std::uint32_t choose = (e & f) ^ ((~e) & g);
    const std::uint32_t temp1 = h + sigma1 + choose + kRoundConstants[index] + words[index];
    const std::uint32_t sigma0 = rotate_right(a, 2U) ^ rotate_right(a, 13U) ^ rotate_right(a, 22U);
    const std::uint32_t majority = (a & b) ^ (a & c) ^ (b & c);
    const std::uint32_t temp2 = sigma0 + majority;

    h = g;
    g = f;
    f = e;
    e = d + temp1;
    d = c;
    c = b;
    b = a;
    a = temp1 + temp2;
  }

  state_[0] += a;
  state_[1] += b;
  state_[2] += c;
  state_[3] += d;
  state_[4] += e;
  state_[5] += f;
  state_[6] += g;
  state_[7] += h;
}

#endif

void Sha256Digest::update(std::span<const std::uint8_t> bytes) {
  if (finished_)
    throw std::logic_error("cannot update a finalized SHA-256 digest");
  constexpr std::uint64_t kMaxBytes = std::numeric_limits<std::uint64_t>::max() / 8U;
  if (bytes.size() > kMaxBytes - total_bytes_)
    throw std::length_error("SHA-256 input exceeds its 64-bit bit-length field");
  if (bytes.empty())
    return;
  total_bytes_ += static_cast<std::uint64_t>(bytes.size());

#if defined(__APPLE__)
  // CommonCrypto takes a 32-bit byte count. Never truncate a large span.
  while (!bytes.empty()) {
    const auto size = std::min<std::size_t>(bytes.size(), std::numeric_limits<CC_LONG>::max());
    if (CC_SHA256_Update(&context_, bytes.data(), static_cast<CC_LONG>(size)) != 1)
      throw std::runtime_error("could not update SHA-256");
    bytes = bytes.subspan(size);
  }
#else
  const std::uint8_t *cursor = bytes.data();
  std::size_t remaining = bytes.size();

  if (block_size_ != 0U) {
    const std::size_t count = std::min(block_.size() - block_size_, remaining);
    std::memcpy(block_.data() + block_size_, cursor, count);
    block_size_ += count;
    cursor += count;
    remaining -= count;
    if (block_size_ != block_.size())
      return;
    process_block(block_.data());
    block_size_ = 0U;
  }

  // Only dispatch complete blocks. Buffered fragments and padding always
  // follow the same scalar path, independent of CPU capabilities.
  const auto blocks = remaining / block_.size();
  if (blocks != 0U) {
    if (!detail::sha256_accelerated_blocks(state_, cursor, blocks, kRoundConstants)) {
      for (std::size_t i = 0; i < blocks; ++i)
        process_block(cursor + i * block_.size());
    }
    cursor += blocks * block_.size();
    remaining -= blocks * block_.size();
  }

  if (remaining != 0U) {
    std::memcpy(block_.data(), cursor, remaining);
    block_size_ = remaining;
  }
#endif
}

std::string Sha256Digest::finish_hex() {
  if (finished_)
    throw std::logic_error("SHA-256 digest was finalized more than once");
  finished_ = true;

  std::string output(64U, '0');
  std::size_t offset = 0U;
#if defined(__APPLE__)
  std::array<unsigned char, CC_SHA256_DIGEST_LENGTH> digest{};
  if (CC_SHA256_Final(digest.data(), &context_) != 1)
    throw std::runtime_error("could not finalize SHA-256");
  for (const auto byte : digest) {
    output[offset++] = hex_digit(byte >> 4U);
    output[offset++] = hex_digit(byte);
  }
#else
  block_[block_size_++] = 0x80U;
  if (block_size_ > 56U) {
    std::fill(block_.begin() + static_cast<std::ptrdiff_t>(block_size_), block_.end(), 0U);
    process_block(block_.data());
    block_size_ = 0U;
  }
  std::fill(block_.begin() + static_cast<std::ptrdiff_t>(block_size_), block_.begin() + 56, 0U);
  const std::uint64_t bit_length = total_bytes_ * 8U;
  for (std::size_t index = 0U; index < 8U; ++index) {
    const unsigned shift = static_cast<unsigned>((7U - index) * 8U);
    block_[56U + index] = static_cast<std::uint8_t>((bit_length >> shift) & 0xffU);
  }
  process_block(block_.data());

  for (const std::uint32_t word : state_) {
    for (int shift = 28; shift >= 0; shift -= 4)
      output[offset++] = hex_digit(word >> static_cast<unsigned>(shift));
  }
#endif
  return output;
}

std::string sha256_hex(std::span<const std::uint8_t> bytes) {
  Sha256Digest digest;
  digest.update(bytes);
  return digest.finish_hex();
}

} // namespace nebula::cli
