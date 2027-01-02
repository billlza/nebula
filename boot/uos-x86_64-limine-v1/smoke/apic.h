#pragma once

#include "paging.h"

static inline uint64_t uos_msr(uint32_t index) {
  uint32_t hi, lo;
  __asm__ __volatile__("rdmsr" : "=a"(lo), "=d"(hi) : "c"(index));
  return ((uint64_t)hi << 32) | lo;
}

static inline uint64_t uos_root(void) {
  uint64_t root;
  __asm__ __volatile__("movq %%cr3, %0" : "=r"(root) : : "memory");
  return root;
}

// Narrow Limine revision-6 machine contract. Four levels, WP, NX, local
// xAPIC at its architectural base, WB for RAM and PAT index 3 for UC MMIO.
// No PCID or global translations can survive a return to the kernel CR3.
static inline uint64_t uos_physical_limit(void) {
  uint32_t a, b, c, d;
  uint64_t cr0, cr4;
  __asm__ __volatile__("movq %%cr0, %0\n\tmovq %%cr4, %1" : "=r"(cr0), "=r"(cr4));
  if (!(cr0 & (1ULL << 16)) || cr4 != (1ULL << 5) || (uos_msr(0xc0000080) & 0xd01) != 0xd00)
    return 0;
  __asm__ __volatile__("cpuid" : "=a"(a), "=b"(b), "=c"(c), "=d"(d) : "a"(1), "c"(0));
  if (!(d & (1U << 9)) || !(d & (1U << 16)))
    return 0;
  if ((uos_msr(0x1b) & ~0x100ULL) != (UOS_APIC_PHYSICAL | 0x800ULL) ||
      (uos_msr(0x277) & 0xff0000ffULL) != 6)
    return 0;
  __asm__ __volatile__("cpuid" : "=a"(a), "=b"(b), "=c"(c), "=d"(d) : "a"(0x80000000U), "c"(0));
  if (a < 0x80000008U)
    return 0;
  __asm__ __volatile__("cpuid" : "=a"(a), "=b"(b), "=c"(c), "=d"(d) : "a"(0x80000008U), "c"(0));
  const uint32_t bits = a & 255;
  if (bits < 32 || bits > 52)
    return 0;
  // The scalar ABI never uses floating-point state. Prevent a user task from
  // exposing another context's state rather than saving an unbounded XSAVE area.
  __asm__ __volatile__("movq %0, %%cr0" : : "r"(cr0 | 8) : "memory");
  return 1ULL << bits;
}

static inline void uos_apic_write(unsigned offset, uint32_t value) {
  *(volatile uint32_t *)(UOS_APIC + offset) = value;
  (void)*(volatile uint32_t *)(UOS_APIC + 0x20);
}

static inline void uos_timer_stop(void) {
  uos_apic_write(0x320, 1U << 16);
  uos_apic_write(0x380, 0);
}

static inline int uos_timer_start(uint8_t vector) {
  if ((*(volatile uint32_t *)(UOS_APIC + 0xf0) & 0x1ff) != 0x1ff)
    return 0;
  uos_apic_write(0x80, 0);                    // TPR
  uos_apic_write(0x3e0, 3);                   // Divide by 16
  uos_apic_write(0x320, (1U << 17) | vector); // Periodic LVT
  uos_apic_write(0x380, 500000);
  if (*(volatile uint32_t *)(UOS_APIC + 0x380) == 500000)
    return 1;
  uos_timer_stop();
  return 0;
}
