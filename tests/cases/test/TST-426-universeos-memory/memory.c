#include "paging.h"

#define CHECK(x)                                                                                   \
  do {                                                                                             \
    if (!(x))                                                                                      \
      return (__LINE__ - 1) % 255 + 1;                                                             \
  } while (0)
enum {
  P = UOS_PAGE_BYTES,
  STACK = UOS_LOW_LIMIT,
  START = STACK + UOS_STACK_BYTES,
  IMAGE = 8 * UOS_LOW_LIMIT,
  EXTRA = 13
};
static _Alignas(4096) uint64_t ram[UOS_FRAME_LIMIT + EXTRA][UOS_WORDS];
static const uint64_t limit = 1ULL << 36;

static int prepare(struct uos_pool *pool, unsigned count) {
  struct limine_memmap_entry low = {0, STACK, LIMINE_MEMMAP_USABLE};
  struct limine_memmap_entry stack = {STACK, UOS_STACK_BYTES, LIMINE_MEMMAP_USABLE};
  struct limine_memmap_entry free = {START, count * P, LIMINE_MEMMAP_USABLE};
  struct limine_memmap_entry skip = {4 * UOS_LOW_LIMIT, P, LIMINE_MEMMAP_BOOTLOADER_RECLAIMABLE};
  struct limine_memmap_entry kernel = {IMAGE, 9 * P, LIMINE_MEMMAP_EXECUTABLE_AND_MODULES};
  struct limine_memmap_entry *entries[] = {&low, &stack, &free, &skip, &kernel};
  struct limine_memmap_response map = {.entry_count = 5, .entries = entries};
  struct limine_hhdm_response mapping = {.offset = 0xffff800000000000ULL};
  struct limine_executable_address_response image = {.physical_base = IMAGE,
                                                     .virtual_base = UOS_IMAGE_BASE};
  uint64_t reserved = 0;
  CHECK(uos_reserve_stack(&map, &mapping, &reserved) == UOS_STACK_OK && reserved == STACK);
  CHECK(uos_prepare_frames(pool, &map, &mapping, &image, 10 * P, reserved, limit) ==
        UOS_INVALID_IMAGE);
  CHECK(!pool->count && !pool->head);
  image.physical_base = START;
  CHECK(uos_prepare_frames(pool, &map, &mapping, &image, P, reserved, limit) == UOS_INVALID_RANGE);
  image.physical_base = IMAGE;
  kernel.type = LIMINE_MEMMAP_ACPI_RECLAIMABLE;
  CHECK(uos_prepare_frames(pool, &map, &mapping, &image, P, reserved, limit) == UOS_INVALID_IMAGE);
  kernel.type = LIMINE_MEMMAP_EXECUTABLE_AND_MODULES;
  CHECK(!pool->count && !pool->head);
  CHECK(uos_prepare_frames(pool, &map, &mapping, &image, 9 * P, reserved, limit) == UOS_MEMORY_OK);
  CHECK(pool->count == (count > UOS_FRAME_LIMIT ? UOS_FRAME_LIMIT : count));
  for (unsigned i = 0; i < pool->count; ++i)
    CHECK(pool->frames[i].physical == START + i * P);
  // Back real frame reads/writes by aligned local storage for the hosted test.
  pool->direct = (uint64_t)ram - START;
  return 0;
}

static int rollback(void) {
  // Vary the arena at every allocation point, including after partial construction.
  for (unsigned i = 1; i <= 14; ++i) {
    struct uos_pool pool = {0};
    struct uos_kernel_map kernel = {0};
    struct uos_space space = {0};
    CHECK(!prepare(&pool, i));
    const enum uos_vm_result r = uos_build_kernel(&pool, &kernel, IMAGE, STACK, 2, 4, 9);
    if (i < 8) {
      CHECK(r == UOS_VM_NO_MEMORY && pool.available == i && !kernel.user_text);
      continue;
    }
    CHECK(r == UOS_VM_OK && pool.available == i - 8);
    const enum uos_vm_result s = uos_new_space(&pool, &kernel, &space, 1);
    if (i < 14) {
      CHECK(s == UOS_VM_NO_MEMORY && !space.owner && !space.tree.tables[0].slot);
    } else {
      CHECK(s == UOS_VM_OK);
      uint64_t dst = 17;
      CHECK(uos_map_zero(&pool, &space, &dst) == UOS_VM_NO_MEMORY && dst == 17);
      CHECK(uos_drop_space(&pool, &space));
    }
    CHECK(pool.available == i - 8);
  }
  return 0;
}

static int ownership(void) {
  struct uos_pool pool = {0};
  struct uos_ref refs[UOS_FRAME_LIMIT] = {{0}};
  struct uos_ref held = {0};
  CHECK(!prepare(&pool, UOS_FRAME_LIMIT + EXTRA));
  for (unsigned i = 0; i < UOS_FRAME_LIMIT; ++i) {
    ram[i][0] = 42;
    CHECK(uos_take(&pool, 1, UOS_ANONYMOUS, &refs[i]) == UOS_VM_OK);
    CHECK(refs[i].slot == i + 1 && !ram[i][0]);
  }
  CHECK(!pool.available && uos_take(&pool, 2, UOS_ANONYMOUS, &held) == UOS_VM_NO_MEMORY &&
        !held.slot);
  struct uos_ref stale = refs[0];
  for (unsigned j = 0; j < UOS_WORDS; ++j)
    ram[0][j] = j + 1;
  CHECK(!uos_release(&pool, 1, UOS_TABLE, &refs[0]));
  CHECK(!uos_release(&pool, 2, UOS_ANONYMOUS, &refs[0]));
  CHECK(!pool.available && ram[0][0] == 1);
  CHECK(uos_release(&pool, 1, UOS_ANONYMOUS, &refs[0]));
  CHECK(!uos_release(&pool, 1, UOS_ANONYMOUS, &refs[0]));
  CHECK(uos_take(&pool, 1, UOS_ANONYMOUS, &held) == UOS_VM_OK);
  CHECK(held.slot == stale.slot && !uos_release(&pool, 1, UOS_ANONYMOUS, &stale));
  for (unsigned j = 0; j < UOS_WORDS; ++j)
    CHECK(!ram[0][j]);
  pool.frames[0].generation = held.generation = __UINT32_MAX__;
  CHECK(uos_release(&pool, 1, UOS_ANONYMOUS, &held));
  CHECK(pool.retired == 1 && !pool.available &&
        uos_take(&pool, 1, UOS_TABLE, &held) == UOS_VM_NO_MEMORY);
  for (unsigned i = 1; i < UOS_FRAME_LIMIT; ++i)
    CHECK(uos_release(&pool, 1, UOS_ANONYMOUS, &refs[i]));
  CHECK(pool.available + pool.retired == pool.count && uos_audit_pool(&pool));
  return 0;
}

static int mappings(void) {
  struct uos_pool pool = {0};
  struct uos_kernel_map k = {0};
  struct uos_space a = {0}, b = {0};
  CHECK(!prepare(&pool, 64));
  CHECK(uos_build_kernel(&pool, &k, IMAGE, STACK, 2, 4, 9) == UOS_VM_OK);
  pool.window = (uint64_t)ram;
  pool.direct = 0;
  const unsigned before = pool.available;
  CHECK(uos_new_space(&pool, &k, &a, 1) == UOS_VM_OK &&
        uos_new_space(&pool, &k, &b, 2) == UOS_VM_OK);
  CHECK(uos_new_space(&pool, &k, &b, 3) == UOS_VM_INVALID);
  for (unsigned i = 0; i < UOS_LEVELS; ++i) {
    CHECK(a.tree.tables[i].slot != b.tree.tables[i].slot);
    CHECK(a.tree.tables[i].slot != k.tree.tables[i].slot);
  }
  const volatile uint64_t *root = uos_table(&pool, &a.tree, 0);
  CHECK(root[511] == uos_table(&pool, &k.tree, 0)[511] && !(root[511] & UOS_USER));
  CHECK(!uos_table(&pool, &k.tree, 0)[0] && (root[0] & UOS_USER));
  const volatile uint64_t *kpt = uos_table(&pool, &k.tree, 3);
  CHECK(kpt[0] == (IMAGE | UOS_PRESENT));
  CHECK(kpt[2] == ((IMAGE + 2 * P) | UOS_PRESENT | UOS_NX));
  CHECK(kpt[4] == ((IMAGE + 4 * P) | UOS_PRESENT | UOS_NX | UOS_WRITE));
  CHECK(!kpt[UOS_KERNEL_STACK_END - 17] && !kpt[UOS_KERNEL_STACK_END]);
  CHECK(!kpt[UOS_ENTRY_STACK_END - UOS_ENTRY_STACK_PAGES - 1] && !kpt[UOS_ENTRY_STACK_END]);
  for (unsigned i = 0; i < UOS_WORDS; ++i) {
    CHECK(!(kpt[i] & UOS_USER));
    CHECK(!(kpt[i] & UOS_WRITE) || (kpt[i] & UOS_NX));
  }
  volatile uint64_t *pt = uos_table(&pool, &a.tree, 3);
  CHECK(pt[0] == ((IMAGE + 3 * P) | UOS_PRESENT | UOS_USER));
  CHECK(!pt[1] && !pt[UOS_WORDS - UOS_USER_STACK_PAGES - 1]);
  for (unsigned i = 0; i < UOS_USER_STACK_PAGES; ++i) {
    CHECK(a.stack[i].slot != b.stack[i].slot);
    CHECK((pt[UOS_WORDS - 1 - i] & UOS_ANON_FLAGS) == UOS_ANON_FLAGS);
  }
  uint64_t va = 0, vb = 0;
  CHECK(uos_map_zero(&pool, &a, &va) == UOS_VM_OK && uos_map_zero(&pool, &b, &vb) == UOS_VM_OK);
  CHECK(va == vb && a.heap[0].slot != b.heap[0].slot);
  uos_view(&pool, a.heap[0].slot)[7] = 123;
  CHECK(!uos_view(&pool, b.heap[0].slot)[7]);
  a.active = 1;
  CHECK(!uos_drop_space(&pool, &a) && uos_unmap(&pool, &a, va) == UOS_VM_INVALID);
  a.active = 0;
  CHECK(uos_unmap(&pool, &a, va + 8) == UOS_VM_INVALID);
  CHECK(uos_unmap(&pool, &a, UOS_USER_BASE) == UOS_VM_INVALID);
  CHECK(uos_unmap(&pool, &a, __UINT64_MAX__) == UOS_VM_INVALID);
  pt[UOS_HEAP_START] ^= UOS_USER;
  CHECK(uos_unmap(&pool, &a, va) == UOS_VM_CORRUPT && a.heap[0].slot);
  pt[UOS_HEAP_START] ^= UOS_USER;
  pt[UOS_HEAP_START] |= UOS_ACCESSED | UOS_DIRTY;
  CHECK(uos_unmap(&pool, &a, va) == UOS_VM_OK && !pt[UOS_HEAP_START]);
  CHECK(uos_unmap(&pool, &a, va) == UOS_VM_INVALID);
  for (unsigned i = 0; i < UOS_HEAP_PAGES; ++i)
    CHECK(uos_map_zero(&pool, &a, &va) == UOS_VM_OK && va == uos_user_address(i));
  CHECK(uos_map_zero(&pool, &a, &va) == UOS_VM_NO_MEMORY);
  CHECK(!uos_view(&pool, a.heap[0].slot)[7]);
  CHECK(uos_drop_space(&pool, &a) && !uos_drop_space(&pool, &a));
  CHECK(uos_drop_space(&pool, &b) && pool.available == before);
  return 0;
}

static int invalid_state(void) {
  struct uos_pool pool = {0};
  struct uos_kernel_map k = {0};
  struct uos_space space = {0};
  CHECK(!prepare(&pool, 15));
  CHECK(uos_build_kernel(&pool, &k, IMAGE, STACK, 2, 4, 9) == UOS_VM_OK);
  CHECK(uos_new_space(&pool, &k, &space, 1) == UOS_VM_OK && pool.available == 1);
  uint64_t address = 11;
  const uint16_t last = pool.head;
  pool.head = 0;
  CHECK(uos_map_zero(&pool, &space, &address) == UOS_VM_CORRUPT && address == 11);
  pool.head = last;
  pool.frames[last - 1].next = last;
  CHECK(uos_map_zero(&pool, &space, &address) == UOS_VM_CORRUPT && address == 11);
  pool.frames[last - 1].next = 0;
  CHECK(uos_map_zero(&pool, &space, &address) == UOS_VM_OK && !pool.available);
  CHECK(uos_map_zero(&pool, &space, &address) == UOS_VM_NO_MEMORY);
  pool.head = last;
  CHECK(uos_map_zero(&pool, &space, &address) == UOS_VM_CORRUPT);
  pool.head = 0;
  CHECK(uos_drop_space(&pool, &space) && pool.available == 7);
  return 0;
}

static int fragmented(void) {
  struct uos_pool pool = {0};
  struct limine_memmap_entry early = {STACK, UOS_STACK_BYTES + 2 * P, LIMINE_MEMMAP_USABLE};
  struct limine_memmap_entry hole = {START + 2 * P, P, LIMINE_MEMMAP_RESERVED};
  struct limine_memmap_entry fragment = {START + 3 * P, 3 * P, LIMINE_MEMMAP_USABLE};
  struct limine_memmap_entry image0 = {IMAGE, P, LIMINE_MEMMAP_EXECUTABLE_AND_MODULES};
  struct limine_memmap_entry image1 = {IMAGE + P, P, LIMINE_MEMMAP_EXECUTABLE_AND_MODULES};
  struct limine_memmap_entry high = {limit - P, P, LIMINE_MEMMAP_USABLE};
  struct limine_memmap_entry *entries[] = {&early, &hole, &fragment, &image0, &image1, &high};
  struct limine_memmap_response map = {.entry_count = 6, .entries = entries};
  struct limine_hhdm_response mapping = {.offset = 0xffff800000000000ULL};
  struct limine_executable_address_response image = {.physical_base = IMAGE,
                                                     .virtual_base = UOS_IMAGE_BASE};
  uint64_t stack = 0;
  CHECK(uos_reserve_stack(&map, &mapping, &stack) == UOS_STACK_OK && stack == STACK);
  const uint64_t rejected[] = {UOS_APIC_PHYSICAL, limit, __UINT64_MAX__ - P + 1};
  for (unsigned i = 0; i < sizeof(rejected) / sizeof(*rejected); ++i) {
    high.base = rejected[i];
    CHECK(uos_prepare_frames(&pool, &map, &mapping, &image, 2 * P, stack, limit) ==
          UOS_INVALID_RANGE);
    CHECK(!pool.count && !pool.available && !pool.head);
  }
  // Invalid tail even after an earlier area could fill the complete arena.
  fragment.length = UOS_FRAME_LIMIT * P;
  high.base = limit;
  CHECK(uos_prepare_frames(&pool, &map, &mapping, &image, 2 * P, stack, limit) ==
        UOS_INVALID_RANGE);
  fragment.length = 3 * P;
  high.base = limit - P;
  CHECK(uos_prepare_frames(&pool, &map, &mapping, &image, 2 * P, stack, limit) == UOS_MEMORY_OK);
  CHECK(pool.count == 6 && pool.frames[2].physical == START + 3 * P &&
        pool.frames[5].physical == limit - P && uos_audit_pool(&pool));
  pool.window = (uint64_t)ram;
  pool.direct = 0;
  struct uos_ref refs[6] = {{0}};
  for (unsigned i = 0; i < 1024; ++i) {
    const uint8_t owner = (uint8_t)(1 + i % 254);
    for (unsigned j = 0; j < 6; ++j) {
      CHECK(uos_take(&pool, owner, UOS_ANONYMOUS, &refs[j]) == UOS_VM_OK);
      volatile uint64_t *page = uos_view(&pool, refs[j].slot);
      CHECK(!page[i % UOS_WORDS]);
      page[(i + 1) % UOS_WORDS] = i + 1;
    }
    CHECK(!pool.head && !pool.available && uos_audit_pool(&pool));
    for (unsigned j = 0; j < 6; ++j)
      CHECK(uos_release(&pool, owner, UOS_ANONYMOUS, &refs[(i + j) % 6]));
    CHECK(pool.available == 6 && uos_audit_pool(&pool));
  }
  pool.frames[pool.head - 1].next = pool.head;
  CHECK(!uos_audit_pool(&pool));
  return 0;
}

int main(void) {
  const int f = fragmented();
  if (f)
    return f;
  const int status = invalid_state();
  if (status)
    return status;
  const int r = rollback();
  if (r)
    return r;
  const int o = ownership();
  return o ? o : mappings();
}
