#pragma once

#include "early_stack.h"

// Single bootstrap CPU, ring 0 only, no IRQs or exception return. The CPU
// fetches an IST stack before saving the fault frame, even with a bad RSP.
// Intel SDM vol. 3A, "Exception and Interrupt Handling in 64-Bit Mode".
struct __attribute__((packed)) uos_tss {
  uint32_t reserved0;
  uint64_t rsp[3];
  uint64_t reserved1;
  uint64_t ist[7];
  uint64_t reserved2;
  uint16_t reserved3;
  uint16_t io_map;
};

struct uos_gate {
  uint16_t low;
  uint16_t selector;
  uint8_t ist;
  uint8_t attributes;
  uint16_t middle;
  uint32_t high;
  uint32_t reserved;
};

struct __attribute__((packed)) uos_descriptor_table {
  uint16_t limit;
  uint64_t base;
};

// In the image's zero-fill region, independent of the loader stack, the
// usable-memory reservation and the UART. No allocation on the fault path.
struct uos_cpu {
  volatile uint64_t stack_physical;
  uint64_t gdt[5];
  struct uos_tss tss;
  _Alignas(16) struct uos_gate idt[32];
  _Alignas(16) uint8_t exception_stack[UOS_PAGE_BYTES];
  _Alignas(16) uint8_t double_fault_stack[UOS_PAGE_BYTES];
};
_Static_assert(sizeof(struct uos_tss) == 104 && __builtin_offsetof(struct uos_tss, ist) == 36 &&
                 __builtin_offsetof(struct uos_tss, io_map) == 102,
               "x86-64 task state");
_Static_assert(sizeof(struct uos_gate) == 16 && sizeof(struct uos_descriptor_table) == 10,
               "x86-64 descriptor format");
_Static_assert(sizeof(struct uos_cpu) == 8864, "bootstrap zero-fill contract");
_Static_assert(__builtin_offsetof(struct uos_cpu, gdt) == 8 &&
                 __builtin_offsetof(struct uos_cpu, idt) == 160,
               "descriptor addresses in the ELF contract");

static struct uos_cpu cpu __attribute__((used));
static const struct uos_descriptor_table tables[2]
  __attribute__((used, aligned(8), section(".boot_tables"))) = {
    {sizeof(cpu.gdt) - 1, (uint64_t)cpu.gdt},
    {sizeof(cpu.idt) - 1, (uint64_t)cpu.idt},
};

// An exception cannot return to the failed instruction. Without the test
// exit port the CPU stays halted. No stack pushes, serial polling or calls.
#define FAULT_HANDLER(name, code)                                                                  \
  __attribute__((naked, noreturn)) static void name(void) {                                        \
    __asm__ __volatile__("movb $" #code ", %al\n\t"                                                \
                         "outb %al, $0xf4\n\t"                                                     \
                         "cli\n1:\thlt\n\tjmp 1b");                                                \
  }

FAULT_HANDLER(invalid_opcode, 0x30)
FAULT_HANDLER(general_protection, 0x31)
FAULT_HANDLER(page_fault, 0x32)
FAULT_HANDLER(double_fault, 0x33)
FAULT_HANDLER(other_fault, 0x34)
#undef FAULT_HANDLER

static inline void uos_set_gate(unsigned vector, void (*handler)(void), uint8_t ist) {
  const uint64_t address = (uint64_t)handler;
  struct uos_gate *gate = &cpu.idt[vector];
  gate->low = (uint16_t)address;
  gate->selector = 8;
  gate->ist = ist;
  gate->attributes = 0x8e; // Present, ring 0, interrupt gate.
  gate->middle = (uint16_t)(address >> 16);
  gate->high = (uint32_t)(address >> 32);
  gate->reserved = 0;
}

static inline void uos_install_fault_stacks(void) {
  cpu.tss.ist[0] = (uint64_t)(cpu.exception_stack + sizeof(cpu.exception_stack));
  cpu.tss.ist[1] = (uint64_t)(cpu.double_fault_stack + sizeof(cpu.double_fault_stack));
  cpu.tss.io_map = sizeof(cpu.tss); // No I/O permission bitmap.
  const uint64_t base = (uint64_t)&cpu.tss;
  cpu.gdt[1] = 0x00af9b000000ffffULL; // 64-bit code, DPL 0.
  cpu.gdt[2] = 0x00cf93000000ffffULL; // Writable data, DPL 0.
  cpu.gdt[3] = (sizeof(cpu.tss) - 1) | ((base & 0xffffff) << 16) | (0x89ULL << 40) |
               ((base & 0xff000000) << 32);
  cpu.gdt[4] = base >> 32;
  for (unsigned i = 0; i < 32; ++i)
    uos_set_gate(i, other_fault, 1);
  uos_set_gate(6, invalid_opcode, 1);
  uos_set_gate(8, double_fault, 2);
  uos_set_gate(13, general_protection, 1);
  uos_set_gate(14, page_fault, 1);

  // Switch segment selectors on the still-valid loader stack. Install the
  // interrupt gates only after the CPU can resolve both TSS stack pointers.
  __asm__ __volatile__("cli\n\t"
                       "lgdt (%0)\n\t"
                       "pushq $8\n\t"
                       "leaq 1f(%%rip), %%rax\n\t"
                       "pushq %%rax\n\t"
                       "lretq\n"
                       "1:\tmovw $16, %%ax\n\t"
                       "movw %%ax, %%ss\n\t"
                       "movw %%ax, %%ds\n\t"
                       "movw %%ax, %%es\n\t"
                       "movw $24, %%ax\n\t"
                       "ltr %%ax\n\t"
                       "lidt (%1)"
                       :
                       : "r"(&tables[0]), "r"(&tables[1])
                       : "rax", "memory", "cc");
}
