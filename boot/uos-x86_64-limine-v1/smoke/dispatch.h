#pragma once

#include "frame.h"

enum uos_syscall {
  UOS_SYS_GETPID,
  UOS_SYS_YIELD,
  UOS_SYS_EXIT,
  UOS_SYS_ALLOC,
  UOS_SYS_FREE_PAGE,
  UOS_SYS_WRITE
};
enum { UOS_TICK_BUDGET = 16, UOS_CALL_BUDGET = 256, UOS_OUTPUT_BYTES = 64 };
enum uos_task_state { UOS_EMPTY, UOS_READY, UOS_EXITED, UOS_FAULTED, UOS_EXPIRED };
enum uos_action { UOS_RESUME, UOS_ROTATE, UOS_REAP, UOS_PANIC };

struct uos_task {
  struct uos_space space;
  struct uos_context ctx;
  uint64_t fault_address;
  enum uos_task_state state;
  unsigned calls, ticks, yields;
  uint8_t status, written;
  uint8_t output[UOS_OUTPUT_BYTES];
};

// Write a bounded record {u64 length, u8 bytes[8]} to this task's transcript.
// A virtual address is never dereferenced as a kernel pointer. Look up only
// this owner's anonymous frame and validate the complete span before copying.
static inline enum uos_action uos_write(struct uos_pool *pool, struct uos_task *task,
                                        uint64_t address) {
  uint64_t *ret = &task->ctx.word[UOS_RAX];
  *ret = (uint64_t)-14;
  if (address < uos_user_address(0) || address >= uos_user_address(UOS_HEAP_PAGES) || address % 8 ||
      address % UOS_PAGE_BYTES > UOS_PAGE_BYTES - 16)
    return UOS_RESUME;
  const unsigned i = (unsigned)((address - uos_user_address(0)) / UOS_PAGE_BYTES);
  const struct uos_ref ref = task->space.heap[i];
  if (!ref.slot)
    return UOS_RESUME;
  if (!uos_owns(pool, ref, task->space.owner, UOS_ANONYMOUS) ||
      !uos_owns(pool, task->space.tree.tables[3], task->space.owner, UOS_TABLE))
    return UOS_PANIC;
  const uint64_t pte = uos_table(pool, &task->space.tree, 3)[UOS_HEAP_START + i];
  if ((pte & ~(uint64_t)(UOS_ACCESSED | UOS_DIRTY)) != (uos_physical(pool, ref) | UOS_ANON_FLAGS))
    return UOS_PANIC;
  const volatile uint64_t *record = uos_view(pool, ref.slot) + (address % UOS_PAGE_BYTES) / 8;
  const uint64_t length = record[0];
  if (!length || length > 8) {
    *ret = (uint64_t)-22;
    return UOS_RESUME;
  }
  if (task->written > sizeof(task->output))
    return UOS_PANIC;
  if (length > sizeof(task->output) - task->written) {
    *ret = (uint64_t)-28;
    return UOS_RESUME;
  }
  const uint64_t chars = record[1];
  for (unsigned n = 0; n < length; ++n)
    task->output[task->written++] = (uint8_t)(chars >> (n * 8));
  *ret = length;
  return UOS_RESUME;
}

// A gate transfers only one scalar argument and one scalar result. Errors
// are negative Int values. Only EXIT, YIELD and the budgets affect scheduling.
static inline enum uos_action uos_service(struct uos_pool *pool, struct uos_task *task) {
  uint64_t *ret = &task->ctx.word[UOS_RAX];
  const uint64_t arg = task->ctx.word[UOS_RDI];
  if (task->calls >= UOS_CALL_BUDGET) {
    task->state = UOS_EXPIRED;
    return UOS_REAP;
  }
  ++task->calls;
  const uint64_t op = *ret;
  *ret = (uint64_t)-22;
  switch (op) {
  case UOS_SYS_GETPID:
    if (!arg)
      *ret = task->space.owner;
    break;
  case UOS_SYS_YIELD:
    if (arg)
      break;
    ++task->yields;
    *ret = 0;
    return UOS_ROTATE;
  case UOS_SYS_EXIT:
    if (arg > 255)
      break;
    task->status = (uint8_t)arg;
    task->state = UOS_EXITED;
    return UOS_REAP;
  case UOS_SYS_ALLOC: {
    if (arg)
      break;
    const enum uos_vm_result result = uos_map_zero(pool, &task->space, ret);
    if (result == UOS_VM_NO_MEMORY)
      *ret = (uint64_t)-12;
    else if (result != UOS_VM_OK)
      return UOS_PANIC;
    break;
  }
  case UOS_SYS_FREE_PAGE: {
    const enum uos_vm_result result = uos_unmap(pool, &task->space, arg);
    if (result == UOS_VM_OK)
      *ret = 0;
    else if (result != UOS_VM_INVALID)
      return UOS_PANIC;
    break;
  }
  case UOS_SYS_WRITE:
    return uos_write(pool, task, arg);
  default:
    *ret = (uint64_t)-38;
  }
  return UOS_RESUME;
}

static inline enum uos_action uos_dispatch(struct uos_pool *pool, struct uos_task *task,
                                           const volatile struct uos_context *saved,
                                           uint64_t fault_address) {
  if (!saved || task->state != UOS_READY || task->space.active || !task->space.owner ||
      task->space.owner == UOS_KERNEL_OWNER || saved->word[UOS_CS] != UOS_USER_CS ||
      saved->word[UOS_SS] != UOS_USER_SS)
    return UOS_PANIC;
  const uint64_t vector = saved->word[UOS_VECTOR];
  if (vector >= 32 && ((vector != UOS_TIMER && vector != UOS_SERVICE) || saved->word[UOS_ERROR]))
    return UOS_PANIC;
  uint64_t *words = task->ctx.word;
  for (unsigned i = 0; i < UOS_REGISTERS; ++i)
    words[i] = saved->word[i];
  // Restore arithmetic flags only. Never import IOPL, NT, DF, AC, TF or VM.
  words[UOS_FLAGS] = (words[UOS_FLAGS] & UOS_ARITHMETIC_FLAGS) | UOS_REQUIRED_FLAGS;
  if (words[UOS_VECTOR] < 32 || !uos_returnable(&task->ctx)) {
    task->fault_address = words[UOS_VECTOR] == 14 ? fault_address : 0;
    task->state = UOS_FAULTED;
    return UOS_REAP;
  }
  if (words[UOS_VECTOR] == UOS_SERVICE)
    return uos_service(pool, task);
  if (task->ticks >= UOS_TICK_BUDGET)
    return UOS_PANIC;
  if (++task->ticks >= UOS_TICK_BUDGET) {
    task->state = UOS_EXPIRED;
    return UOS_REAP;
  }
  return UOS_ROTATE;
}
