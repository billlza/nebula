/* Match the portable SHA-3 dispatch to the selected XKCP backend. */
#include "vendor/oqs_mini/sha3/xkcp_low/KeccakP-1600/plain-64bits/KeccakP-1600-SnP.h"

#ifndef KeccakF1600_FastLoop_supported
#error "The selected XKCP implementation must provide KeccakF1600_FastLoop_Absorb"
#endif

/* liboqs 0.17.0 uses a different spelling at the call site than in its
 * dispatch table. Keep the compatibility mapping private to this unit. */
#define Keccak_FastLoop_Absorb_ptr Keccak_FastLoopAbsorb_ptr
#include "vendor/oqs_mini/sha3/xkcp_sha3.c"
#undef Keccak_FastLoop_Absorb_ptr
