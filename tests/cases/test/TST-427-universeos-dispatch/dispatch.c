#include "runqueue.h"

#define CHECK(e)                                                                                   \
  do {                                                                                             \
    if (!(e))                                                                                      \
      return (__LINE__ - 1) % 255 + 1;                                                             \
  } while (0)
enum {
  KERNEL_FRAMES = UOS_LEVELS + UOS_ENTRY_STACK_PAGES,
  BATCH_FRAMES = (UOS_LEVELS + UOS_USER_STACK_PAGES) * UOS_TASK_LIMIT,
  ARENA = KERNEL_FRAMES + BATCH_FRAMES + 3
};
static _Alignas(4096) uint64_t memory[ARENA][UOS_WORDS];
static struct uos_system sys;

static int initialize(void) {
  const uint64_t base = UOS_LOW_LIMIT + UOS_STACK_BYTES;
  struct limine_memmap_entry ram = {UOS_LOW_LIMIT, UOS_STACK_BYTES + ARENA * UOS_PAGE_BYTES,
                                    LIMINE_MEMMAP_USABLE};
  struct limine_memmap_entry image = {8 * UOS_LOW_LIMIT, 7 * UOS_PAGE_BYTES,
                                      LIMINE_MEMMAP_EXECUTABLE_AND_MODULES};
  struct limine_memmap_entry *entries[] = {&ram, &image};
  struct limine_memmap_response map = {.entry_count = 2, .entries = entries};
  struct limine_hhdm_response mapping = {.offset = 0xffff800000000000ULL};
  struct limine_executable_address_response executable = {.physical_base = image.base,
                                                          .virtual_base = UOS_IMAGE_BASE};
  uint64_t stack = 0;
  CHECK(uos_reserve_stack(&map, &mapping, &stack) == UOS_STACK_OK);
  CHECK(uos_prepare_frames(&sys.pool, &map, &mapping, &executable, image.length, stack,
                           1ULL << 36) == UOS_MEMORY_OK);
  sys.pool.direct = (uint64_t)memory - base;
  CHECK(uos_build_kernel(&sys.pool, &sys.kernel, image.base, stack, 2, 4, 7) == UOS_VM_OK);
  sys.pool.window = (uint64_t)memory;
  sys.pool.direct = 0;
  CHECK(uos_audit_pool(&sys.pool));
  return 0;
}

static int pressure(void) {
  const unsigned initial = sys.pool.available;
  struct uos_ref held[ARENA] = {{0}};
  for (unsigned i = 0; i < initial; ++i)
    CHECK(uos_take(&sys.pool, 128, UOS_ANONYMOUS, &held[i]) == UOS_VM_OK);
  // Fail at every allocation in every slot. Return one real frame per trial.
  for (unsigned n = 0; n < BATCH_FRAMES; ++n) {
    CHECK(uos_spawn_batch(&sys) == UOS_OUT_OF_FRAMES);
    CHECK(!sys.ready && sys.pool.available == n && uos_audit_pool(&sys.pool));
    for (unsigned i = 0; i < UOS_TASK_LIMIT; ++i)
      CHECK(sys.task[i].state == UOS_EMPTY && uos_empty_space(&sys.task[i].space));
    CHECK(uos_release(&sys.pool, 128, UOS_ANONYMOUS, &held[n]));
  }
  sys.task[UOS_TASK_LIMIT - 1].state = UOS_READY;
  CHECK(uos_spawn_batch(&sys) == UOS_BAD_SCHEDULE && !sys.ready &&
        sys.pool.available == BATCH_FRAMES);
  sys.task[UOS_TASK_LIMIT - 1].state = UOS_EMPTY;
  CHECK(!uos_spawn_batch(&sys) && sys.ready == (1U << UOS_TASK_LIMIT) - 1);
  CHECK(!sys.pool.available && uos_audit_pool(&sys.pool));
  CHECK(uos_spawn_batch(&sys) == UOS_BAD_SCHEDULE);
  CHECK(uos_finish_turn(&sys, 0, UOS_REAP) == UOS_BAD_RETURN);
  struct uos_task *t = &sys.task[0];
  struct uos_context call = t->ctx;
  call.word[UOS_VECTOR] = UOS_SERVICE;
  call.word[UOS_RAX] = UOS_SYS_ALLOC;
  CHECK(uos_dispatch(&sys.pool, t, &call, 0) == UOS_RESUME);
  CHECK(t->ctx.word[UOS_RAX] == (uint64_t)-12 && !t->space.heap[0].slot);
  for (unsigned n = BATCH_FRAMES; n < initial; ++n)
    CHECK(uos_release(&sys.pool, 128, UOS_ANONYMOUS, &held[n]));
  return 0;
}

static int transitions(void) {
  struct uos_task *t = &sys.task[0];
  struct uos_context frame = t->ctx;
  CHECK(uos_returnable(&frame));
  frame.word[UOS_FLAGS] |= 0x3000;
  CHECK(!uos_returnable(&frame));
  frame.word[UOS_FLAGS] = 2;
  CHECK(!uos_returnable(&frame));
  frame.word[UOS_FLAGS] = __UINT64_MAX__;
  frame.word[UOS_CS] = 8;
  CHECK(uos_dispatch(&sys.pool, t, &frame, 0) == UOS_PANIC);
  frame.word[UOS_CS] = UOS_USER_CS;
  frame.word[UOS_VECTOR] = 128;
  frame.word[UOS_ERROR] = 1;
  CHECK(uos_dispatch(&sys.pool, t, &frame, 0) == UOS_PANIC);
  frame.word[UOS_ERROR] = 0;
  frame.word[UOS_VECTOR] = 199;
  CHECK(uos_dispatch(&sys.pool, t, &frame, 0) == UOS_PANIC);
  frame.word[UOS_VECTOR] = UOS_TIMER;
  t->space.active = 1;
  CHECK(!uos_can_enter(&sys.pool, &sys.kernel, &t->space, 1));
  CHECK(uos_dispatch(&sys.pool, t, &frame, 0) == UOS_PANIC);
  t->space.active = 0;
  CHECK(uos_dispatch(&sys.pool, t, &frame, 0) == UOS_ROTATE);
  CHECK(t->ctx.word[UOS_FLAGS] == (UOS_ARITHMETIC_FLAGS | UOS_REQUIRED_FLAGS));
  CHECK(uos_returnable(&t->ctx) && uos_can_enter(&sys.pool, &sys.kernel, &t->space, 1));
  CHECK(!uos_finish_turn(&sys, 0, UOS_ROTATE) && sys.preemptions == 1);
  CHECK(!uos_can_enter(&sys.pool, &sys.kernel, &t->space, 2));
  volatile uint64_t *root = uos_table(&sys.pool, &t->space.tree, 0);
  volatile uint64_t *pt = uos_table(&sys.pool, &t->space.tree, 3);
  root[511] |= UOS_USER;
  CHECK(!uos_can_enter(&sys.pool, &sys.kernel, &t->space, 1));
  root[511] ^= UOS_USER;
  pt[0] |= UOS_WRITE;
  CHECK(!uos_can_enter(&sys.pool, &sys.kernel, &t->space, 1));
  pt[0] ^= UOS_WRITE;
  pt[UOS_WORDS - 1] ^= UOS_NX;
  CHECK(!uos_can_enter(&sys.pool, &sys.kernel, &t->space, 1));
  pt[UOS_WORDS - 1] ^= UOS_NX;
  CHECK(uos_can_enter(&sys.pool, &sys.kernel, &t->space, 1));
  return 0;
}

static enum uos_action invoke(unsigned i, uint64_t service, uint64_t argument) {
  struct uos_task *t = &sys.task[i];
  struct uos_context frame = t->ctx;
  frame.word[UOS_VECTOR] = UOS_SERVICE;
  frame.word[UOS_RAX] = service;
  frame.word[UOS_RDI] = argument;
  return uos_dispatch(&sys.pool, t, &frame, 0);
}

static int services(void) {
  struct uos_task *t = &sys.task[0];
  const uint64_t *rax = &t->ctx.word[UOS_RAX];
  CHECK(invoke(0, UOS_SYS_GETPID, 0) == UOS_RESUME && *rax == 1);
  CHECK(invoke(0, 0x100000000ULL, 0) == UOS_RESUME && *rax == (uint64_t)-38);
  for (unsigned i = UOS_SYS_GETPID; i <= UOS_SYS_FREE_PAGE; ++i)
    CHECK(invoke(0, i, 999) == UOS_RESUME && *rax == (uint64_t)-22);
  CHECK(!t->written && !t->yields && t->state == UOS_READY);
  CHECK(invoke(0, UOS_SYS_YIELD, 0) == UOS_ROTATE && t->yields == 1 && !*rax);
  CHECK(!uos_finish_turn(&sys, 0, UOS_ROTATE) && sys.preemptions == 1);
  const uint64_t address = uos_user_address(0);
  CHECK(invoke(0, UOS_SYS_ALLOC, 0) == UOS_RESUME && *rax == address);
  volatile uint64_t *bytes = uos_view(&sys.pool, t->space.heap[0].slot);
  CHECK(!bytes[0]);
  const uint64_t bad[] = {0,
                          __UINT64_MAX__,
                          UOS_IMAGE_BASE,
                          UOS_USER_BASE,
                          UOS_USER_TOP - 16,
                          address + 1,
                          address + UOS_PAGE_BYTES - 8,
                          uos_user_address(1)};
  for (unsigned i = 0; i < sizeof(bad) / sizeof(*bad); ++i)
    CHECK(invoke(0, UOS_SYS_WRITE, bad[i]) == UOS_RESUME && *rax == (uint64_t)-14 && !t->written);
  CHECK(invoke(0, UOS_SYS_WRITE, address) == UOS_RESUME && *rax == (uint64_t)-22);
  bytes[0] = 9;
  CHECK(invoke(0, UOS_SYS_WRITE, address) == UOS_RESUME && *rax == (uint64_t)-22);
  bytes[0] = 8;
  bytes[1] = 0x4847464544434241ULL;
  CHECK(invoke(1, UOS_SYS_WRITE, address) == UOS_RESUME);
  CHECK(sys.task[1].ctx.word[UOS_RAX] == (uint64_t)-14 && !sys.task[1].written);
  volatile uint64_t *pt = uos_table(&sys.pool, &t->space.tree, 3);
  pt[UOS_HEAP_START] ^= UOS_USER;
  CHECK(invoke(0, UOS_SYS_WRITE, address) == UOS_PANIC && !t->written);
  pt[UOS_HEAP_START] ^= UOS_USER;
  for (unsigned i = 0; i < UOS_OUTPUT_BYTES; i += 8)
    CHECK(invoke(0, UOS_SYS_WRITE, address) == UOS_RESUME && *rax == 8 && t->written == i + 8);
  for (unsigned i = 0; i < UOS_OUTPUT_BYTES; ++i)
    CHECK(t->output[i] == 'A' + (i % 8));
  CHECK(invoke(0, UOS_SYS_WRITE, address) == UOS_RESUME && *rax == (uint64_t)-28);
  ++t->written;
  CHECK(invoke(0, UOS_SYS_WRITE, address) == UOS_PANIC);
  --t->written;
  CHECK(invoke(0, UOS_SYS_FREE_PAGE, address) == UOS_RESUME && !*rax);
  CHECK(!bytes[0] && !bytes[1]);
  CHECK(invoke(0, UOS_SYS_WRITE, address) == UOS_RESUME && *rax == (uint64_t)-14);
  return 0;
}

static int reap_all(void) {
  for (unsigned i = 0; i < UOS_TASK_LIMIT; ++i) {
    struct uos_task *t = &sys.task[i];
    CHECK(invoke(i, UOS_SYS_ALLOC, 0) == UOS_RESUME && t->ctx.word[UOS_RAX] == uos_user_address(0));
    volatile uint64_t *first = uos_view(&sys.pool, t->space.heap[0].slot);
    CHECK(!first[0]);
    first[0] = 91;
    if (i == 0) {
      struct uos_context tick = t->ctx;
      tick.word[UOS_VECTOR] = UOS_TIMER;
      for (unsigned n = t->ticks + 1; n < UOS_TICK_BUDGET; ++n)
        CHECK(uos_dispatch(&sys.pool, t, &tick, 0) == UOS_ROTATE);
      CHECK(uos_dispatch(&sys.pool, t, &tick, 0) == UOS_REAP && t->state == UOS_EXPIRED);
    } else if (i == 1) {
      for (unsigned n = t->calls; n < UOS_CALL_BUDGET; ++n)
        CHECK(invoke(i, UOS_SYS_GETPID, 0) == UOS_RESUME);
      CHECK(invoke(i, UOS_SYS_EXIT, 0) == UOS_REAP && t->state == UOS_EXPIRED);
    } else if (i == 2 || i == 3) {
      struct uos_context bad = t->ctx;
      bad.word[UOS_VECTOR] = i == 2 ? 14 : UOS_TIMER;
      bad.word[UOS_RSP] = UOS_IMAGE_BASE;
      CHECK(uos_dispatch(&sys.pool, t, &bad, 123) == UOS_REAP && t->state == UOS_FAULTED);
      CHECK(t->fault_address == (i == 2 ? 123 : 0));
    } else {
      CHECK(invoke(i, UOS_SYS_EXIT, 255) == UOS_REAP && t->state == UOS_EXITED && t->status == 255);
    }
    CHECK(!uos_finish_turn(&sys, i, UOS_REAP) && sys.reaped == i + 1);
    CHECK(!first[0] && uos_empty_space(&t->space) && uos_audit_pool(&sys.pool));
    CHECK(uos_finish_turn(&sys, i, UOS_REAP) == UOS_BAD_SCHEDULE);
    CHECK(invoke(i, UOS_SYS_GETPID, 0) == UOS_PANIC);
  }
  CHECK(!sys.ready && sys.pool.available == ARENA - KERNEL_FRAMES);
  return 0;
}

int main(void) {
  int status = initialize();
  if (!status)
    status = pressure();
  if (!status)
    status = transitions();
  if (!status)
    status = services();
  if (!status)
    status = reap_all();
  return status;
}
