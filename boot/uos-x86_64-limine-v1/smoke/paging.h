#pragma once

#include "frames.h"

// Exactly one 2 MiB window per half. No global or huge entries, no recursive
// page-table mapping. A CR3 switch invalidates the previous non-PCID context.
enum {
  UOS_LEVELS = 4,
  UOS_KERNEL_STACK_END = 64,
  UOS_ENTRY_STACK_END = 80,
  UOS_ENTRY_STACK_PAGES = 4,
  UOS_WINDOW_START = 128,
  UOS_APIC_PAGE = 511,
  UOS_USER_BASE = 0x400000,
  UOS_USER_STACK_PAGES = 2,
  UOS_USER_TOP = UOS_USER_BASE + UOS_PAGE_BYTES * UOS_WORDS,
  UOS_HEAP_START = 16,
  UOS_HEAP_PAGES = 8,
  UOS_PRESENT = 1,
  UOS_WRITE = 2,
  UOS_USER = 4,
  UOS_UNCACHED = 24,
  UOS_ACCESSED = 32,
  UOS_DIRTY = 64
};
#define UOS_NX (1ULL << 63)
#define UOS_KERNEL_TOP (UOS_IMAGE_BASE + UOS_KERNEL_STACK_END * UOS_PAGE_BYTES)
#define UOS_ENTRY_TOP (UOS_IMAGE_BASE + UOS_ENTRY_STACK_END * UOS_PAGE_BYTES)
#define UOS_APIC (UOS_IMAGE_BASE + UOS_APIC_PAGE * UOS_PAGE_BYTES)
#define UOS_WINDOW (UOS_IMAGE_BASE + UOS_WINDOW_START * UOS_PAGE_BYTES)
#define UOS_ANON_FLAGS (UOS_NX | UOS_USER | UOS_WRITE | UOS_PRESENT)

_Static_assert(UOS_WINDOW_START + UOS_FRAME_LIMIT < UOS_APIC_PAGE, "bounded direct map");
_Static_assert(UOS_HEAP_START + UOS_HEAP_PAGES + UOS_USER_STACK_PAGES < UOS_WORDS, "stack guard");

struct uos_tree {
  struct uos_ref tables[UOS_LEVELS];
};

struct uos_kernel_map {
  struct uos_tree tree;
  struct uos_ref entry[UOS_ENTRY_STACK_PAGES];
  uint64_t user_text;
};

struct uos_space {
  struct uos_tree tree;
  struct uos_ref stack[UOS_USER_STACK_PAGES];
  struct uos_ref heap[UOS_HEAP_PAGES];
  uint8_t owner, active;
};

static inline volatile uint64_t *uos_table(const struct uos_pool *pool, const struct uos_tree *tree,
                                           unsigned level) {
  return uos_view(pool, tree->tables[level].slot);
}

static inline int uos_drop_tree(struct uos_pool *pool, struct uos_tree *tree, uint8_t owner) {
  // Always sever the root before recycling the children. No task is active.
  for (unsigned i = 0; i < UOS_LEVELS; ++i)
    if (tree->tables[i].slot && !uos_release(pool, owner, UOS_TABLE, &tree->tables[i]))
      return 0;
  return 1;
}

static inline enum uos_vm_result uos_build_tree(struct uos_pool *pool, struct uos_tree *tree,
                                                uint8_t owner, uint64_t va) {
  for (unsigned i = 0; i < UOS_LEVELS; ++i)
    if (tree->tables[i].slot)
      return UOS_VM_INVALID;
  for (unsigned i = 0; i < UOS_LEVELS; ++i) {
    const enum uos_vm_result result = uos_take(pool, owner, UOS_TABLE, &tree->tables[i]);
    if (result != UOS_VM_OK)
      return uos_drop_tree(pool, tree, owner) ? result : UOS_VM_CORRUPT;
  }
  const uint64_t flags = UOS_PRESENT | UOS_WRITE | (owner == UOS_KERNEL_OWNER ? 0 : UOS_USER);
  for (unsigned level = 0; level + 1 < UOS_LEVELS; ++level) {
    const unsigned offset = (unsigned)(va >> (39 - 9 * level)) & 511;
    uos_table(pool, tree, level)[offset] = uos_physical(pool, tree->tables[level + 1]) | flags;
  }
  return UOS_VM_OK;
}

// Page counts describe consecutive RX, R-only (ending in the embedded task),
// then RW pages. All writable, data and MMIO mappings are non-executable.
static inline enum uos_vm_result uos_build_kernel(struct uos_pool *pool,
                                                  struct uos_kernel_map *kernel, uint64_t base,
                                                  uint64_t stack, unsigned rx, unsigned ro_end,
                                                  unsigned pages) {
  if (!rx || rx >= ro_end || ro_end >= pages ||
      pages >= UOS_KERNEL_STACK_END - UOS_STACK_BYTES / UOS_PAGE_BYTES ||
      (base | stack) % UOS_PAGE_BYTES || kernel->user_text)
    return UOS_VM_INVALID;
  enum uos_vm_result result = uos_build_tree(pool, &kernel->tree, UOS_KERNEL_OWNER, UOS_IMAGE_BASE);
  if (result != UOS_VM_OK)
    return result;
  for (unsigned i = 0; i < UOS_ENTRY_STACK_PAGES; ++i) {
    result = uos_take(pool, UOS_KERNEL_OWNER, UOS_INTERRUPT_STACK, &kernel->entry[i]);
    if (result != UOS_VM_OK) {
      while (i)
        if (!uos_release(pool, UOS_KERNEL_OWNER, UOS_INTERRUPT_STACK, &kernel->entry[--i]))
          return UOS_VM_CORRUPT;
      return uos_drop_tree(pool, &kernel->tree, UOS_KERNEL_OWNER) ? result : UOS_VM_CORRUPT;
    }
  }
  const uint64_t data = UOS_PRESENT | UOS_WRITE | UOS_NX;
  volatile uint64_t *pt = uos_table(pool, &kernel->tree, 3);
  for (unsigned i = 0; i < pages; ++i)
    pt[i] = (base + i * UOS_PAGE_BYTES) | (i < rx       ? UOS_PRESENT
                                           : i < ro_end ? UOS_PRESENT | UOS_NX
                                                        : data);
  // No HHDM alias to the kernel, user code, loader, firmware or unused RAM.
  for (unsigned i = 0; i < UOS_STACK_BYTES / UOS_PAGE_BYTES; ++i)
    pt[UOS_KERNEL_STACK_END - UOS_STACK_BYTES / UOS_PAGE_BYTES + i] =
      (stack + i * UOS_PAGE_BYTES) | data;
  for (unsigned i = 0; i < UOS_ENTRY_STACK_PAGES; ++i)
    pt[UOS_ENTRY_STACK_END - UOS_ENTRY_STACK_PAGES + i] =
      uos_physical(pool, kernel->entry[i]) | data;
  for (unsigned i = 0; i < pool->count; ++i)
    pt[UOS_WINDOW_START + i] = pool->frames[i].physical | data;
  pt[UOS_APIC_PAGE] = UOS_APIC_PHYSICAL | UOS_UNCACHED | data;
  kernel->user_text = base + (ro_end - 1) * UOS_PAGE_BYTES;
  return UOS_VM_OK;
}

static inline uint64_t uos_user_address(unsigned index) {
  return UOS_USER_BASE + (UOS_HEAP_START + index) * UOS_PAGE_BYTES;
}

static inline int uos_empty_space(const struct uos_space *space) {
  if (space->owner || space->active)
    return 0;
  for (unsigned i = 0; i < UOS_LEVELS; ++i)
    if (space->tree.tables[i].slot || space->tree.tables[i].generation)
      return 0;
  for (unsigned i = 0; i < UOS_USER_STACK_PAGES; ++i)
    if (space->stack[i].slot || space->stack[i].generation)
      return 0;
  for (unsigned i = 0; i < UOS_HEAP_PAGES; ++i)
    if (space->heap[i].slot || space->heap[i].generation)
      return 0;
  return 1;
}

// Check each link used for the privilege transition. The software only
// writes leaf entries while this address space is inactive. Accessed and
// dirty bits belong to the processor and may change on a valid mapping.
static inline int uos_can_enter(const struct uos_pool *pool, const struct uos_kernel_map *kernel,
                                const struct uos_space *space, uint8_t owner) {
  if (space->active || !owner || owner == UOS_KERNEL_OWNER || space->owner != owner ||
      !uos_owns(pool, kernel->tree.tables[1], UOS_KERNEL_OWNER, UOS_TABLE))
    return 0;
  for (unsigned i = 0; i < UOS_LEVELS; ++i)
    if (!uos_owns(pool, space->tree.tables[i], owner, UOS_TABLE))
      return 0;
  const uint64_t branch = UOS_WRITE | UOS_PRESENT;
  const uint64_t stable = ~(uint64_t)UOS_ACCESSED;
  if ((uos_table(pool, &space->tree, 0)[511] & stable) !=
      (uos_physical(pool, kernel->tree.tables[1]) | branch))
    return 0;
  for (unsigned i = 0; i + 1 < UOS_LEVELS; ++i) {
    const unsigned index = (unsigned)((uint64_t)UOS_USER_BASE >> (39 - 9 * i)) & 511;
    if ((uos_table(pool, &space->tree, i)[index] & stable) !=
        (uos_physical(pool, space->tree.tables[i + 1]) | branch | UOS_USER))
      return 0;
  }
  const volatile uint64_t *pt = uos_table(pool, &space->tree, 3);
  if ((pt[0] & stable) != (kernel->user_text | UOS_USER | UOS_PRESENT) ||
      pt[UOS_WORDS - 1 - UOS_USER_STACK_PAGES])
    return 0;
  const uint64_t leaf = stable & ~(uint64_t)UOS_DIRTY;
  for (unsigned i = 0; i < UOS_USER_STACK_PAGES; ++i)
    if (!uos_owns(pool, space->stack[i], owner, UOS_USER_STACK) ||
        (pt[UOS_WORDS - 1 - i] & leaf) != (uos_physical(pool, space->stack[i]) | UOS_ANON_FLAGS))
      return 0;
  for (unsigned i = 0; i < UOS_HEAP_PAGES; ++i) {
    const struct uos_ref ref = space->heap[i];
    const uint64_t pte = pt[UOS_HEAP_START + i];
    if (ref.slot ? !uos_owns(pool, ref, owner, UOS_ANONYMOUS) ||
                     (pte & leaf) != (uos_physical(pool, ref) | UOS_ANON_FLAGS)
                 : pte || ref.generation)
      return 0;
  }
  return 1;
}

static inline int uos_forget(struct uos_pool *pool, struct uos_space *space, unsigned index,
                             struct uos_ref *ref, enum uos_kind kind) {
  if (!uos_owns(pool, *ref, space->owner, kind))
    return 0;
  volatile uint64_t *pt = uos_table(pool, &space->tree, 3);
  const uint64_t hardware = UOS_ACCESSED | UOS_DIRTY;
  if ((pt[index] & ~hardware) != (uos_physical(pool, *ref) | UOS_ANON_FLAGS))
    return 0;
  pt[index] = 0;
  return uos_release(pool, space->owner, kind, ref);
}

static inline int uos_drop_space(struct uos_pool *pool, struct uos_space *space) {
  if (space->active || !space->owner || space->owner == UOS_KERNEL_OWNER)
    return 0;
  for (unsigned i = 0; i < UOS_LEVELS; ++i)
    if (!uos_owns(pool, space->tree.tables[i], space->owner, UOS_TABLE))
      return 0;
  for (unsigned i = 0; i < UOS_HEAP_PAGES; ++i)
    if (space->heap[i].slot &&
        !uos_forget(pool, space, UOS_HEAP_START + i, &space->heap[i], UOS_ANONYMOUS))
      return 0;
  for (unsigned i = 0; i < UOS_USER_STACK_PAGES; ++i)
    if (space->stack[i].slot &&
        !uos_forget(pool, space, UOS_WORDS - 1 - i, &space->stack[i], UOS_USER_STACK))
      return 0;
  if (!uos_drop_tree(pool, &space->tree, space->owner))
    return 0;
  space->owner = 0;
  return 1;
}

static inline enum uos_vm_result uos_new_space(struct uos_pool *pool,
                                               const struct uos_kernel_map *kernel,
                                               struct uos_space *space, uint8_t owner) {
  if (!owner || owner == UOS_KERNEL_OWNER || !uos_empty_space(space) || !kernel->user_text ||
      !uos_owns(pool, kernel->tree.tables[0], UOS_KERNEL_OWNER, UOS_TABLE))
    return UOS_VM_INVALID;
  enum uos_vm_result result = uos_build_tree(pool, &space->tree, owner, UOS_USER_BASE);
  if (result != UOS_VM_OK)
    return result;
  space->owner = owner;
  uos_table(pool, &space->tree, 0)[511] = uos_table(pool, &kernel->tree, 0)[511];
  volatile uint64_t *pt = uos_table(pool, &space->tree, 3);
  pt[0] = kernel->user_text | UOS_USER | UOS_PRESENT; // RX, never writable.
  for (unsigned i = 0; i < UOS_USER_STACK_PAGES; ++i) {
    result = uos_take(pool, owner, UOS_USER_STACK, &space->stack[i]);
    if (result != UOS_VM_OK)
      return uos_drop_space(pool, space) ? result : UOS_VM_CORRUPT;
    pt[UOS_WORDS - 1 - i] = uos_physical(pool, space->stack[i]) | UOS_ANON_FLAGS;
  }
  return UOS_VM_OK;
}

// Called only from the supervisor, after switching away from the user CR3.
static inline enum uos_vm_result uos_map_zero(struct uos_pool *pool, struct uos_space *space,
                                              uint64_t *address) {
  if (space->active || !address || !space->owner || space->owner == UOS_KERNEL_OWNER)
    return UOS_VM_INVALID;
  if (!uos_owns(pool, space->tree.tables[3], space->owner, UOS_TABLE))
    return UOS_VM_CORRUPT;
  volatile uint64_t *pt = uos_table(pool, &space->tree, 3);
  for (unsigned i = 0; i < UOS_HEAP_PAGES; ++i) {
    if (space->heap[i].slot)
      continue;
    if (pt[UOS_HEAP_START + i])
      return UOS_VM_CORRUPT;
    const enum uos_vm_result result = uos_take(pool, space->owner, UOS_ANONYMOUS, &space->heap[i]);
    if (result != UOS_VM_OK)
      return result;
    pt[UOS_HEAP_START + i] = uos_physical(pool, space->heap[i]) | UOS_ANON_FLAGS;
    *address = uos_user_address(i);
    return UOS_VM_OK;
  }
  return UOS_VM_NO_MEMORY;
}

static inline enum uos_vm_result uos_unmap(struct uos_pool *pool, struct uos_space *space,
                                           uint64_t address) {
  if (space->active || !space->owner || space->owner == UOS_KERNEL_OWNER ||
      address < uos_user_address(0) || address >= uos_user_address(UOS_HEAP_PAGES) ||
      address % UOS_PAGE_BYTES)
    return UOS_VM_INVALID;
  const unsigned i = (unsigned)((address - uos_user_address(0)) / UOS_PAGE_BYTES);
  if (!uos_owns(pool, space->tree.tables[3], space->owner, UOS_TABLE))
    return UOS_VM_CORRUPT;
  if (!space->heap[i].slot)
    return UOS_VM_INVALID;
  return uos_forget(pool, space, UOS_HEAP_START + i, &space->heap[i], UOS_ANONYMOUS)
           ? UOS_VM_OK
           : UOS_VM_CORRUPT;
}
