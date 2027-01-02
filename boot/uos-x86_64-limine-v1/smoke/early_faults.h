#pragma once

#include "context.h"

// Single bootstrap CPU with ring transitions through interrupt gates. The CPU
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
  uint64_t gdt[7];
  struct uos_tss tss;
  _Alignas(16) struct uos_gate idt[256];
  _Alignas(16) uint8_t exception_stack[UOS_PAGE_BYTES];
  _Alignas(16) uint8_t double_fault_stack[UOS_PAGE_BYTES];
};
_Static_assert(sizeof(struct uos_tss) == 104 && __builtin_offsetof(struct uos_tss, ist) == 36 &&
                 __builtin_offsetof(struct uos_tss, io_map) == 102,
               "x86-64 task state");
_Static_assert(sizeof(struct uos_gate) == 16 && sizeof(struct uos_descriptor_table) == 10,
               "x86-64 descriptor format");
_Static_assert(sizeof(struct uos_cpu) == 12464, "bootstrap zero-fill contract");
_Static_assert(__builtin_offsetof(struct uos_cpu, gdt) == 8 &&
                 __builtin_offsetof(struct uos_cpu, idt) == 176,
               "descriptor addresses in the ELF contract");

static struct uos_cpu cpu __attribute__((used, section(".bss.cpu")));

static inline int uos_captured_on_kernel_stack(const volatile struct uos_context *saved) {
  const uint64_t exception_top = (uint64_t)(cpu.exception_stack + sizeof(cpu.exception_stack));
  if ((uint64_t)saved == exception_top - sizeof(*saved))
    return saved->word[UOS_VECTOR] < 32;
  if ((uint64_t)saved != UOS_ENTRY_TOP - sizeof(*saved))
    return 0;
  return saved->word[UOS_VECTOR] == UOS_TIMER || saved->word[UOS_VECTOR] == UOS_SERVICE;
}

static const struct uos_descriptor_table tables[2]
  __attribute__((used, aligned(8), section(".boot_tables"))) = {
    {sizeof(cpu.gdt) - 1, (uint64_t)cpu.gdt},
    {sizeof(cpu.idt) - 1, (uint64_t)cpu.idt},
};

// An exception in supervisor mode never returns. Only a hardware frame
// from CPL3 can enter the scheduler, with one normalized error word.
#define FATAL(code) "movb $" #code ", %al\n\toutb %al, $0xf4\n\tcli\n2:\thlt\n\tjmp 2b"
#define TRAP(name, vector, error, status)                                                          \
  __attribute__((naked, noreturn)) static void name(void) {                                        \
    __asm__ __volatile__(error "testb $3, 16(%rsp)\n\tjz 1f\n\t"                                   \
                               "pushq $" #vector "\n\tjmp uos_capture\n1:\t" FATAL(status));       \
  }
#define ZERO_ERROR "pushq $0\n\t"
TRAP(divide_fault, 0, ZERO_ERROR, 0x34)
TRAP(debug_fault, 1, ZERO_ERROR, 0x34)
TRAP(breakpoint, 3, ZERO_ERROR, 0x34)
TRAP(overflow, 4, ZERO_ERROR, 0x34)
TRAP(bound_fault, 5, ZERO_ERROR, 0x34)
TRAP(invalid_opcode, 6, ZERO_ERROR, 0x30)
TRAP(device_fault, 7, ZERO_ERROR, 0x34)
TRAP(invalid_task, 10, "", 0x34)
TRAP(no_segment, 11, "", 0x34)
TRAP(stack_fault, 12, "", 0x34)
TRAP(general_protection, 13, "", 0x31)
TRAP(page_fault, 14, "", 0x32)
TRAP(alignment_fault, 17, "", 0x34)
TRAP(timer_tick, 64, ZERO_ERROR, 0x34)
TRAP(service_gate, 128, ZERO_ERROR, 0x34)

__attribute__((naked, noreturn)) static void double_fault(void) {
  __asm__ __volatile__(FATAL(0x33));
}
__attribute__((naked, noreturn)) static void other_fault(void) {
  __asm__ __volatile__(FATAL(0x34));
}
__attribute__((naked)) static void spurious(void) { __asm__ __volatile__("iretq"); }
#undef ZERO_ERROR
#undef TRAP
#undef FATAL

static inline void uos_set_gate(unsigned vector, void (*handler)(void), uint8_t ist) {
  const uint64_t address = (uint64_t)handler;
  struct uos_gate *gate = &cpu.idt[vector];
  gate->low = (uint16_t)address;
  gate->selector = 8;
  gate->ist = ist;
  gate->attributes =
    vector == UOS_SERVICE ? 0xee : 0x8e; // Only the syscall gate permits INT from CPL3.
  gate->middle = (uint16_t)(address >> 16);
  gate->high = (uint32_t)(address >> 32);
  gate->reserved = 0;
}

static inline void uos_install_fault_stacks(void) {
  cpu.tss.rsp[0] = UOS_ENTRY_TOP;
  cpu.tss.ist[0] = (uint64_t)(cpu.exception_stack + sizeof(cpu.exception_stack));
  cpu.tss.ist[1] = (uint64_t)(cpu.double_fault_stack + sizeof(cpu.double_fault_stack));
  cpu.tss.io_map = sizeof(cpu.tss); // No I/O permission bitmap.
  const uint64_t base = (uint64_t)&cpu.tss;
  cpu.gdt[1] = 0x00af9b000000ffffULL; // 64-bit code, DPL 0.
  cpu.gdt[2] = 0x00cf93000000ffffULL; // Writable data, DPL 0.
  cpu.gdt[3] = (sizeof(cpu.tss) - 1) | ((base & 0xffffff) << 16) | (0x89ULL << 40) |
               ((base & 0xff000000) << 32);
  cpu.gdt[4] = base >> 32;
  cpu.gdt[5] = 0x00cff3000000ffffULL; // User data.
  cpu.gdt[6] = 0x00affb000000ffffULL; // User code.
  for (unsigned i = 0; i < 32; ++i)
    uos_set_gate(i, other_fault, 1);
  uos_set_gate(0, divide_fault, 1);
  uos_set_gate(1, debug_fault, 1);
  uos_set_gate(3, breakpoint, 1);
  uos_set_gate(4, overflow, 1);
  uos_set_gate(5, bound_fault, 1);
  uos_set_gate(6, invalid_opcode, 1);
  uos_set_gate(7, device_fault, 1);
  uos_set_gate(8, double_fault, 2);
  uos_set_gate(10, invalid_task, 1);
  uos_set_gate(11, no_segment, 1);
  uos_set_gate(12, stack_fault, 1);
  uos_set_gate(13, general_protection, 1);
  uos_set_gate(14, page_fault, 1);
  uos_set_gate(17, alignment_fault, 1);
  uos_set_gate(UOS_TIMER, timer_tick, 0);
  uos_set_gate(UOS_SERVICE, service_gate, 0);
  uos_set_gate(255, spurious, 0);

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
