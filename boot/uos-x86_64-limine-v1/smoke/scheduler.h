#pragma once

#include "apic.h"
#include "early_faults.h"
#include "runqueue.h"

extern int64_t nebula_uos_v1_i_iii_next_ready(int64_t, int64_t, int64_t);

static inline int uos_schedule(struct uos_system *s) {
  const uint64_t root = uos_physical(&s->pool, s->kernel.tree.tables[0]);
  unsigned cursor = 0;
  while (s->ready) {
    const int64_t selected = nebula_uos_v1_i_iii_next_ready(cursor, s->ready, UOS_TASK_LIMIT);
    if (selected < 0 || selected >= UOS_TASK_LIMIT || !(s->ready & (1U << selected)))
      return UOS_BAD_SCHEDULE;
    const unsigned i = (unsigned)selected;
    struct uos_task *task = &s->task[i];
    enum uos_action action;
    do {
      if (task->state != UOS_READY ||
          !uos_can_enter(&s->pool, &s->kernel, &task->space, (uint8_t)(i + 1)) ||
          !uos_returnable(&task->ctx) || uos_root() != root)
        return UOS_BAD_RETURN;
      task->space.active = 1;
      const volatile struct uos_context *capture =
        uos_enter(&task->ctx, uos_physical(&s->pool, task->space.tree.tables[0]));
      uint64_t cr2;
      __asm__ __volatile__("movq %%cr2, %0" : "=r"(cr2));
      if (uos_root() != root)
        return UOS_BAD_TABLES;
      if (!uos_captured_on_kernel_stack(capture))
        return UOS_BAD_RETURN;
      task->space.active = 0;
      if (capture->word[UOS_VECTOR] == UOS_TIMER)
        uos_apic_write(0xb0, 0); // EOI only after the kernel root has been restored.
      action = uos_dispatch(&s->pool, task, capture, cr2);
    } while (action == UOS_RESUME);
    const int status = uos_finish_turn(s, i, action);
    if (status)
      return status;
    cursor = (i + 1) % UOS_TASK_LIMIT;
  }
  return 0;
}

static inline int uos_run(struct uos_system *s) {
  if (!uos_timer_start(UOS_TIMER))
    return UOS_BAD_TIMER;
  const int status = uos_schedule(s);
  uos_timer_stop();
  return status;
}
