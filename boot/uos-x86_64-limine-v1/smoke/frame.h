#pragma once

#include "paging.h"

// Register order is the wire format between the interrupt stubs and C.
// The last five words are the hardware IRETQ frame for CPL3.
enum uos_register {
  UOS_R15,
  UOS_R14,
  UOS_R13,
  UOS_R12,
  UOS_R11,
  UOS_R10,
  UOS_R9,
  UOS_R8,
  UOS_RBP,
  UOS_RDI,
  UOS_RSI,
  UOS_RDX,
  UOS_RCX,
  UOS_RBX,
  UOS_RAX,
  UOS_VECTOR,
  UOS_ERROR,
  UOS_RIP,
  UOS_CS,
  UOS_FLAGS,
  UOS_RSP,
  UOS_SS,
  UOS_REGISTERS
};
enum { UOS_TIMER = 64, UOS_SERVICE = 128, UOS_USER_CS = 0x33, UOS_USER_SS = 0x2b };
enum { UOS_REQUIRED_FLAGS = 0x202, UOS_ARITHMETIC_FLAGS = 0x8d5 };
struct uos_context {
  uint64_t word[UOS_REGISTERS];
};
_Static_assert(UOS_RDI == 9 && UOS_RAX == 14 && UOS_RIP == 17 && sizeof(struct uos_context) == 176,
               "register frame ABI");

static inline void uos_init_context(struct uos_context *ctx) {
  volatile uint64_t *words = ctx->word;
  for (unsigned i = 0; i < UOS_REGISTERS; ++i)
    words[i] = 0;
  words[UOS_RIP] = UOS_USER_BASE;
  words[UOS_CS] = UOS_USER_CS;
  words[UOS_FLAGS] = UOS_REQUIRED_FLAGS;
  words[UOS_RSP] = UOS_USER_TOP - sizeof(uint64_t);
  words[UOS_SS] = UOS_USER_SS;
}

static inline int uos_returnable(const struct uos_context *ctx) {
  const uint64_t *w = ctx->word;
  return w[UOS_CS] == UOS_USER_CS && w[UOS_SS] == UOS_USER_SS &&
         (w[UOS_FLAGS] & ~(uint64_t)UOS_ARITHMETIC_FLAGS) == UOS_REQUIRED_FLAGS &&
         w[UOS_RIP] >= UOS_USER_BASE && w[UOS_RIP] < UOS_USER_BASE + UOS_PAGE_BYTES &&
         w[UOS_RSP] >= UOS_USER_TOP - UOS_USER_STACK_PAGES * UOS_PAGE_BYTES &&
         w[UOS_RSP] < UOS_USER_TOP;
}
