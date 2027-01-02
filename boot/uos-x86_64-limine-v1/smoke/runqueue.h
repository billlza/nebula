#pragma once

#include "dispatch.h"

enum {
  UOS_TASK_LIMIT = 9,
  UOS_BAD_MACHINE = 0x28,
  UOS_BAD_TABLES = 0x29,
  UOS_BAD_SCHEDULE = 0x2a,
  UOS_BAD_RETURN = 0x2b,
  UOS_BAD_OUTCOME = 0x2c,
  UOS_BAD_RECLAIM = 0x2d,
  UOS_BAD_TIMER = 0x2e
};

_Static_assert(UOS_TASK_LIMIT > 0 && UOS_TASK_LIMIT <= 32, "ready bitmap");

struct uos_system {
  struct uos_pool pool;
  struct uos_kernel_map kernel;
  struct uos_task task[UOS_TASK_LIMIT];
  uint32_t ready;
  unsigned rotations, preemptions, reaped;
};
_Static_assert(sizeof(struct uos_system) == 7736 && sizeof(struct uos_task) == 392 &&
                 __builtin_offsetof(struct uos_system, task[0].ctx) == 4312,
               "scheduler and saved register locations in the CPU trace");

// Keep a distinct entry in the CPU trace for each creation transaction.
// The supervisor is always on its own root before it releases any child.
__attribute__((used, noinline)) static int uos_spawn_batch(struct uos_system *s) {
  if (s->ready || s->reaped || s->rotations || s->preemptions)
    return UOS_BAD_SCHEDULE;
  for (unsigned i = 0; i < UOS_TASK_LIMIT; ++i)
    if (s->task[i].state != UOS_EMPTY || !uos_empty_space(&s->task[i].space))
      return UOS_BAD_SCHEDULE;
  for (unsigned i = 0; i < UOS_TASK_LIMIT; ++i) {
    struct uos_task *t = &s->task[i];
    const enum uos_vm_result r = uos_new_space(&s->pool, &s->kernel, &t->space, (uint8_t)(i + 1));
    if (r != UOS_VM_OK) {
      while (i) {
        struct uos_task *prior = &s->task[--i];
        if (!uos_drop_space(&s->pool, &prior->space))
          return UOS_BAD_RECLAIM;
        prior->state = UOS_EMPTY;
        s->ready &= ~(1U << i);
      }
      return r == UOS_VM_NO_MEMORY ? UOS_OUT_OF_FRAMES : UOS_BAD_TABLES;
    }
    uos_init_context(&t->ctx);
    t->state = UOS_READY;
    s->ready |= 1U << i;
  }
  return 0;
}

static inline int uos_finish_turn(struct uos_system *s, unsigned i, enum uos_action action) {
  if (i >= UOS_TASK_LIMIT || !(s->ready & (1U << i)))
    return UOS_BAD_SCHEDULE;
  struct uos_task *task = &s->task[i];
  if (task->space.active || task->space.owner != i + 1)
    return UOS_BAD_RETURN;
  if (action == UOS_REAP) {
    if (task->state != UOS_EXITED && task->state != UOS_FAULTED && task->state != UOS_EXPIRED)
      return UOS_BAD_RETURN;
    if (!uos_drop_space(&s->pool, &task->space))
      return UOS_BAD_RECLAIM;
    s->ready &= ~(1U << i);
    ++s->reaped;
  } else if (action == UOS_ROTATE && task->state == UOS_READY) {
    ++s->rotations;
    if (task->ctx.word[UOS_VECTOR] == UOS_TIMER && (s->ready & ~(1U << i)))
      ++s->preemptions;
  } else {
    return UOS_BAD_RETURN;
  }
  return 0;
}
