#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>

#if !defined(__APPLE__) && (defined(__GNUC__) || defined(__clang__)) && !defined(_MSC_VER)
#if defined(__x86_64__)
#include <cpuid.h>
#include <immintrin.h>
#define NEBULA_SHA256_X86 1
#elif defined(__linux__) && defined(__aarch64__) && defined(__AARCH64EL__)
#include <arm_neon.h>
#include <asm/hwcap.h>
#include <sys/auxv.h>
#define NEBULA_SHA256_ARM 1
#endif
#endif

namespace nebula::cli::detail {

using Sha256State = std::array<std::uint32_t, 8>;

#if defined(NEBULA_SHA256_X86)

inline bool sha256_instructions_available() noexcept {
  unsigned a, b, c, d;
  return __get_cpuid(1, &a, &b, &c, &d) && (c & bit_SSSE3) != 0 &&
         __get_cpuid_count(7, 0, &a, &b, &c, &d) && (b & bit_SHA) != 0;
}

// Keep the higher ISA local to this routine. The binary also runs on older
// x86-64 hosts, where the portable transform consumes the same blocks.
__attribute__((target("sha,ssse3")))
inline void sha256_native_blocks(Sha256State &state, const std::uint8_t *input,
                                 std::size_t count, const std::uint32_t *constants) noexcept {
  __m128i abcd, efgh;
  std::memcpy(&abcd, state.data(), sizeof(abcd));
  std::memcpy(&efgh, state.data() + 4, sizeof(efgh));
  // SHA256RNDS2 expects ABEF and CDGH from high to low lane.
  const auto dcba = _mm_shuffle_epi32(abcd, 0x1b);
  const auto hgfe = _mm_shuffle_epi32(efgh, 0x1b);
  auto abef = _mm_unpackhi_epi64(hgfe, dcba);
  auto cdgh = _mm_unpacklo_epi64(hgfe, dcba);
  const auto big_endian = _mm_setr_epi8(3, 2, 1, 0, 7, 6, 5, 4, 11, 10, 9, 8, 15, 14, 13, 12);

  for (std::size_t block = 0; block < count; ++block, input += 64) {
    const auto original_abef = abef;
    const auto original_cdgh = cdgh;
    __m128i message[4];
    for (unsigned group = 0; group < 16; ++group) {
      const auto slot = group % 4;
      if (group < 4) {
        __m128i raw;
        std::memcpy(&raw, input + group * 16, sizeof(raw));
        message[slot] = _mm_shuffle_epi8(raw, big_endian);
      } else {
        const auto last = message[(slot + 3) % 4];
        const auto w7 = _mm_alignr_epi8(last, message[(slot + 2) % 4], 4);
        const auto partial = _mm_sha256msg1_epu32(message[slot], message[(slot + 1) % 4]);
        message[slot] = _mm_sha256msg2_epu32(_mm_add_epi32(partial, w7), last);
      }
      __m128i round;
      std::memcpy(&round, constants + group * 4, sizeof(round));
      const auto words = _mm_add_epi32(round, message[slot]);
      cdgh = _mm_sha256rnds2_epu32(cdgh, abef, words);
      abef = _mm_sha256rnds2_epu32(abef, cdgh, _mm_srli_si128(words, 8));
    }
    abef = _mm_add_epi32(abef, original_abef);
    cdgh = _mm_add_epi32(cdgh, original_cdgh);
  }
  abcd = _mm_shuffle_epi32(_mm_unpackhi_epi64(cdgh, abef), 0x1b);
  efgh = _mm_shuffle_epi32(_mm_unpacklo_epi64(cdgh, abef), 0x1b);
  std::memcpy(state.data(), &abcd, sizeof(abcd));
  std::memcpy(state.data() + 4, &efgh, sizeof(efgh));
}

#elif defined(NEBULA_SHA256_ARM)

inline bool sha256_instructions_available() noexcept {
  return (::getauxval(AT_HWCAP) & HWCAP_SHA2) != 0;
}

__attribute__((target("+crypto")))
inline void sha256_native_blocks(Sha256State &state, const std::uint8_t *input,
                                 std::size_t count, const std::uint32_t *constants) noexcept {
  auto abcd = vld1q_u32(state.data());
  auto efgh = vld1q_u32(state.data() + 4);
  for (std::size_t block = 0; block < count; ++block, input += 64) {
    const auto original_abcd = abcd;
    const auto original_efgh = efgh;
    uint32x4_t message[4];
    for (unsigned group = 0; group < 16; ++group) {
      const auto slot = group % 4;
      if (group < 4) {
        message[slot] = vreinterpretq_u32_u8(vrev32q_u8(vld1q_u8(input + group * 16)));
      } else {
        const auto partial = vsha256su0q_u32(message[slot], message[(slot + 1) % 4]);
        message[slot] = vsha256su1q_u32(partial, message[(slot + 2) % 4], message[(slot + 3) % 4]);
      }
      const auto words = vaddq_u32(message[slot], vld1q_u32(constants + group * 4));
      const auto prev_abcd = abcd;
      abcd = vsha256hq_u32(abcd, efgh, words);
      efgh = vsha256h2q_u32(efgh, prev_abcd, words);
    }
    abcd = vaddq_u32(abcd, original_abcd);
    efgh = vaddq_u32(efgh, original_efgh);
  }
  vst1q_u32(state.data(), abcd);
  vst1q_u32(state.data() + 4, efgh);
}

#endif

#if defined(NEBULA_SHA256_X86) || defined(NEBULA_SHA256_ARM)
inline bool sha256_accelerated_blocks(Sha256State &state, const std::uint8_t *input,
                                      std::size_t count, const std::uint32_t *constants) noexcept {
  static const bool supported = sha256_instructions_available();
  if (!supported) return false;
  sha256_native_blocks(state, input, count, constants);
  return true;
}
#else
inline bool sha256_accelerated_blocks(Sha256State &, const std::uint8_t *, std::size_t,
                                      const std::uint32_t *) noexcept {
  return false;
}
#endif

} // namespace nebula::cli::detail

#undef NEBULA_SHA256_X86
#undef NEBULA_SHA256_ARM
