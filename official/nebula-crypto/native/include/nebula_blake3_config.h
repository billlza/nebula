#pragma once

#include "blake3.h"

// Keep serial compression on the portable path. Only the multi-chunk
// implementation needs an elevated ISA, in its own translation unit.
#define BLAKE3_NO_SSE2 1
#define BLAKE3_NO_SSE41 1
#define BLAKE3_NO_AVX512 1
#if !defined(__x86_64__) || (!defined(__GNUC__) && !defined(__clang__)) || defined(_MSC_VER)
#define BLAKE3_NO_AVX2 1
#endif
