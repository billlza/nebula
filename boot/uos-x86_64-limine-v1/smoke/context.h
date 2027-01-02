#pragma once

#include "frame.h"

// A single non-nesting supervisor continuation. Interrupts are masked
// everywhere except CPL3. The parent stack stays supervisor-only in every
// address space and is disjoint from the hardware entry and IST stacks.
static uint64_t uos_supervisor_sp __attribute__((used));

__attribute__((naked)) static const volatile struct uos_context *
uos_enter(const struct uos_context *frame __attribute__((unused)),
          uint64_t root __attribute__((unused))) {
  __asm__ __volatile__(
    "pushq %rbp\n\tpushq %rbx\n\tpushq %r12\n\tpushq %r13\n\tpushq %r14\n\tpushq %r15\n\t"
    "movq %cr3, %rax\n\tpushq %rax\n\tmovq %rsp, uos_supervisor_sp(%rip)\n\t"
    "movq %rsi, %cr3\n\t"
    "movw $0x2b, %ax\n\tmovw %ax, %ds\n\tmovw %ax, %es\n\tmovw %ax, %fs\n\tmovw %ax, %gs\n\t"
    "movq %rdi, %rsp\n\t"
    "popq %r15\n\tpopq %r14\n\tpopq %r13\n\tpopq %r12\n\tpopq %r11\n\tpopq %r10\n\t"
    "popq %r9\n\tpopq %r8\n\tpopq %rbp\n\tpopq %rdi\n\tpopq %rsi\n\tpopq %rdx\n\t"
    "popq %rcx\n\tpopq %rbx\n\tpopq %rax\n\taddq $16, %rsp\n\tiretq");
}

// No C call on a user-provided stack. Leave the captured frame on RSP0 or
// IST1, restore the kernel root first, then return to the waiting dispatcher.
__attribute__((used, naked, noreturn)) static void uos_capture(void) {
  __asm__ __volatile__(
    "cld\n\tpushq %rax\n\tpushq %rbx\n\tpushq %rcx\n\tpushq %rdx\n\tpushq %rsi\n\t"
    "pushq %rdi\n\tpushq %rbp\n\tpushq %r8\n\tpushq %r9\n\tpushq %r10\n\t"
    "pushq %r11\n\tpushq %r12\n\tpushq %r13\n\tpushq %r14\n\tpushq %r15\n\t"
    "movq %rsp, %rax\n\tmovq uos_supervisor_sp(%rip), %rsp\n\t"
    "popq %rcx\n\tmovq %rcx, %cr3\n\t"
    "movw $16, %cx\n\tmovw %cx, %ss\n\tmovw %cx, %ds\n\tmovw %cx, %es\n\t"
    "movw %cx, %fs\n\tmovw %cx, %gs\n\t"
    "popq %r15\n\tpopq %r14\n\tpopq %r13\n\tpopq %r12\n\tpopq %rbx\n\tpopq %rbp\n\tretq");
}
