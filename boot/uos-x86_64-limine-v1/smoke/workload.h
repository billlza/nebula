#pragma once

#include "scheduler.h"

extern _Bool nebula_uos_v1_b_iiiiib_report(int64_t, int64_t, int64_t, int64_t, int64_t, _Bool);

// Hold actual frames until the last user stack will be one page short.
// The failed transaction must unwind all nine address spaces. Return the
// pressure allocation only after checking rollback, then start normally.
static inline int uos_pressure_probe(struct uos_system *s, unsigned initial) {
  enum {
    required = UOS_TASK_LIMIT * (UOS_LEVELS + UOS_USER_STACK_PAGES),
    // Two full user quotas and one transient page for the unmap probe.
    peak = required + 2 * UOS_HEAP_PAGES + 1,
    pressure_owner = UOS_KERNEL_OWNER - 1
  };
  if (initial < peak)
    return UOS_OUT_OF_FRAMES;
  struct uos_ref held[UOS_FRAME_LIMIT];
  unsigned n = 0;
  while (s->pool.available >= required) {
    struct uos_ref ref = {0};
    if (n == UOS_FRAME_LIMIT ||
        uos_take(&s->pool, pressure_owner, UOS_ANONYMOUS, &ref) != UOS_VM_OK)
      return UOS_BAD_TABLES;
    uos_view(&s->pool, ref.slot)[0] = ref.slot;
    held[n++] = ref;
  }
  if (uos_spawn_batch(s) != UOS_OUT_OF_FRAMES || s->ready || s->pool.available != required - 1 ||
      !uos_audit_pool(&s->pool))
    return UOS_BAD_RECLAIM;
  while (n) {
    struct uos_ref *ref = &held[--n];
    volatile uint64_t *words = uos_view(&s->pool, ref->slot);
    if (*words != ref->slot || !uos_release(&s->pool, pressure_owner, UOS_ANONYMOUS, ref) || *words)
      return UOS_BAD_RECLAIM;
  }
  return s->pool.available == initial && uos_audit_pool(&s->pool) ? 0 : UOS_BAD_RECLAIM;
}

// Acceptance policy belongs to this workload, not to the scheduler or fault
// handlers. All nine tasks run the same Nebula image at the same address.
static inline int uos_workload(const struct uos_system *s, unsigned initial) {
  if (s->ready || s->reaped != UOS_TASK_LIMIT || s->pool.retired || s->pool.available != initial ||
      !uos_audit_pool(&s->pool))
    return UOS_BAD_RECLAIM;
  unsigned returned = 0, expired = 0, faults = 0;
  for (unsigned i = 0; i < UOS_TASK_LIMIT; ++i) {
    const struct uos_task *t = &s->task[i];
    const uint64_t *w = t->ctx.word;
    if (!uos_empty_space(&t->space))
      return UOS_BAD_RECLAIM;
    if (i == 0) {
      if (t->state == UOS_FAULTED)
        return UOS_BAD_OUTCOME;
      if (t->state != UOS_EXPIRED || t->ticks != UOS_TICK_BUDGET || t->calls != 1 || t->yields)
        return UOS_BAD_TIMER;
      ++expired;
    } else if (i == 1 || i == 2) {
      if (t->state != UOS_EXITED || t->status || t->yields != 1 || t->written != 1 ||
          t->output[0] != (uint8_t)('A' + i - 1))
        return UOS_BAD_OUTCOME;
      ++returned;
    } else {
      if (t->state != UOS_FAULTED || t->written)
        return UOS_BAD_OUTCOME;
      // CPL3 port input (#GP), kernel read, write to RX code, stale data,
      // stack guard (four #PFs), then a dynamic alignment trap (#UD).
      const uint64_t vector = i == 3 ? 13 : i == 8 ? 6 : 14;
      const uint64_t address = i == 4   ? UOS_IMAGE_BASE
                               : i == 5 ? UOS_USER_BASE
                               : i == 6 ? uos_user_address(0)
                               : i == 7 ? UOS_USER_TOP - (UOS_USER_STACK_PAGES + 1) * UOS_PAGE_BYTES
                                        : 0;
      const uint64_t error = i == 4 ? 5 : i == 5 ? 7 : (i == 6 || i == 7) ? 4 : 0;
      if (w[UOS_VECTOR] != vector || t->fault_address != address || w[UOS_ERROR] != error)
        return UOS_BAD_OUTCOME;
      ++faults;
    }
  }
  if (!s->preemptions)
    return UOS_BAD_TIMER;
  if (!nebula_uos_v1_b_iiiiib_report(s->task[1].output[0], s->task[2].output[0], faults, expired,
                                     returned, s->preemptions != 0))
    return 17; // Same missing-COM1 exit as the Nebula entry.
  return 0;
}
