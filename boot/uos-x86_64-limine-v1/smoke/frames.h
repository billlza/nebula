#pragma once

#include "early_stack.h"

// The fixed bootstrap arena bounds both metadata and the supervisor's direct
// mapping. Holes in the physical map do not consume slots. Zero denotes no
// allocation in a frame reference or a free-list link.
enum {
  UOS_FRAME_LIMIT = 256,
  UOS_KERNEL_OWNER = 255,
  UOS_WORDS = UOS_PAGE_BYTES / sizeof(uint64_t)
};

enum uos_kind {
  UOS_FREE,
  UOS_TABLE,
  UOS_INTERRUPT_STACK,
  UOS_USER_STACK,
  UOS_ANONYMOUS,
  UOS_RETIRED
};

enum uos_vm_result { UOS_VM_OK, UOS_VM_NO_MEMORY, UOS_VM_INVALID, UOS_VM_CORRUPT };

struct uos_frame {
  uint64_t physical;
  uint32_t generation;
  uint16_t next;
  uint8_t owner, kind;
};

struct uos_ref {
  uint32_t generation;
  uint16_t slot;
};

struct uos_pool {
  struct uos_frame frames[UOS_FRAME_LIMIT];
  uint64_t direct, window;
  uint16_t count, head, available, retired;
};

enum uos_memory_status {
  UOS_MEMORY_OK = 0,
  UOS_INVALID_IMAGE = 0x25,
  UOS_INVALID_RANGE = 0x26,
  UOS_OUT_OF_FRAMES = 0x27
};

#define UOS_IMAGE_BASE 0xffffffff80000000ULL
#define UOS_APIC_PHYSICAL 0xfee00000ULL

// Called after the complete Limine map has passed uos_reserve_stack. The
// loader owns the response until CR3 changes. Never retain a loader pointer.
static inline enum uos_memory_status
uos_prepare_frames(struct uos_pool *pool, const struct limine_memmap_response *map,
                   const struct limine_hhdm_response *mapping,
                   const struct limine_executable_address_response *image, uint64_t extent,
                   uint64_t stack, uint64_t ceiling) {
  if (!image || image->revision || image->virtual_base != UOS_IMAGE_BASE || !extent ||
      (extent | image->physical_base) % UOS_PAGE_BYTES || image->physical_base >= ceiling ||
      extent > ceiling - image->physical_base)
    return UOS_INVALID_IMAGE;
  if (!pool || pool->count || pool->head || pool->available || pool->retired || !map ||
      map->revision || !map->entries || !mapping || mapping->revision || !stack ||
      stack % UOS_PAGE_BYTES || stack >= ceiling || UOS_STACK_BYTES > ceiling - stack ||
      !map->entry_count || map->entry_count > UOS_MAX_MAP_ENTRIES)
    return UOS_INVALID_RANGE;

  // Validate the entire input even when the arena filled in an early region.
  // Do not expose a partially initialized pool on any rejection.
  uint64_t pages[UOS_FRAME_LIMIT];
  uint16_t count = 0;
  uint64_t image_end = image->physical_base;
  int found_stack = 0;
  for (uint64_t i = 0; i < map->entry_count; ++i) {
    const struct limine_memmap_entry *e = map->entries[i];
    if (!e || !e->length || e->length > __UINT64_MAX__ - e->base)
      return UOS_INVALID_RANGE;
    const uint64_t end = e->base + e->length;
    if (e->type == LIMINE_MEMMAP_EXECUTABLE_AND_MODULES && e->base <= image_end && end > image_end)
      image_end = end;
    if (e->type != LIMINE_MEMMAP_USABLE)
      continue;
    if (end > ceiling || ((e->base | end) % UOS_PAGE_BYTES) ||
        (e->base < UOS_APIC_PHYSICAL + UOS_PAGE_BYTES && end > UOS_APIC_PHYSICAL) ||
        (e->base < image->physical_base + extent && end > image->physical_base))
      return UOS_INVALID_RANGE;
    if (e->base <= stack && stack + UOS_STACK_BYTES <= end)
      found_stack = 1;
    uint64_t start = e->base < UOS_LOW_LIMIT ? UOS_LOW_LIMIT : e->base;
    for (uint64_t p = start; p < end && count < UOS_FRAME_LIMIT; p += UOS_PAGE_BYTES) {
      if (p >= stack && p < stack + UOS_STACK_BYTES)
        continue;
      if (count && p <= pages[count - 1])
        return UOS_INVALID_RANGE;
      pages[count++] = p;
    }
  }
  if (image_end < image->physical_base + extent ||
      (image->physical_base < UOS_APIC_PHYSICAL + UOS_PAGE_BYTES &&
       image->physical_base + extent > UOS_APIC_PHYSICAL))
    return UOS_INVALID_IMAGE;
  if (!found_stack)
    return UOS_INVALID_RANGE;
  if (!count)
    return UOS_OUT_OF_FRAMES;
  pool->direct = mapping->offset;
  pool->window = 0;
  pool->count = pool->available = count;
  pool->head = 1;
  for (uint16_t i = 0; i < count; ++i) {
    pool->frames[i].physical = pages[i];
    pool->frames[i].kind = UOS_FREE;
    pool->frames[i].generation = 0;
    pool->frames[i].owner = 0;
    pool->frames[i].next = i + 1 < count ? (uint16_t)(i + 2) : 0;
  }
  return UOS_MEMORY_OK;
}

static inline volatile uint64_t *uos_view(const struct uos_pool *pool, uint16_t slot) {
  const uint64_t i = slot - 1;
  return (volatile uint64_t *)(pool->window ? pool->window + i * UOS_PAGE_BYTES
                                            : pool->direct + pool->frames[i].physical);
}

static inline void uos_scrub(const struct uos_pool *pool, uint16_t slot) {
  volatile uint64_t *words = uos_view(pool, slot);
  for (unsigned i = 0; i < UOS_WORDS; ++i)
    words[i] = 0;
}

static inline int uos_owns(const struct uos_pool *pool, struct uos_ref ref, uint8_t owner,
                           enum uos_kind kind) {
  if (!owner || !ref.generation || !ref.slot || pool->count > UOS_FRAME_LIMIT ||
      ref.slot > pool->count || kind <= UOS_FREE || kind >= UOS_RETIRED)
    return 0;
  const struct uos_frame *frame = &pool->frames[ref.slot - 1];
  return frame->owner == owner && frame->kind == kind && frame->generation == ref.generation &&
         !frame->next;
}

static inline int uos_free_head_valid(const struct uos_pool *pool) {
  if (!pool->count || pool->count > UOS_FRAME_LIMIT ||
      pool->available + pool->retired > pool->count)
    return 0;
  if (!pool->available)
    return !pool->head;
  if (!pool->head || pool->head > pool->count)
    return 0;
  const struct uos_frame *first = &pool->frames[pool->head - 1];
  return first->kind == UOS_FREE && !first->owner && first->generation != __UINT32_MAX__ &&
         (pool->available == 1
            ? first->next == 0
            : first->next && first->next != pool->head && first->next <= pool->count);
}

// A full bounded walk at handoff and shutdown, outside the allocation path.
// An early terminator, an orphaned frame or a cycle invalidates the receipt.
static inline int uos_audit_pool(const struct uos_pool *pool) {
  if (!uos_free_head_valid(pool))
    return 0;
  unsigned free_count = 0, retired = 0;
  for (unsigned i = 0; i < pool->count; ++i) {
    const struct uos_frame *frame = &pool->frames[i];
    if (!frame->physical || frame->physical % UOS_PAGE_BYTES ||
        (i && frame->physical <= pool->frames[i - 1].physical))
      return 0;
    if (frame->kind == UOS_FREE) {
      if (frame->owner || frame->generation == __UINT32_MAX__)
        return 0;
      ++free_count;
    } else if (frame->kind == UOS_RETIRED) {
      if (frame->owner || frame->next || frame->generation != __UINT32_MAX__)
        return 0;
      ++retired;
    } else if (frame->kind > UOS_RETIRED || frame->next || !frame->owner || !frame->generation)
      return 0;
  }
  if (free_count != pool->available || retired != pool->retired)
    return 0;
  uint16_t slot = pool->head;
  for (unsigned i = 0; i < free_count; ++i) {
    if (!slot || slot > pool->count || pool->frames[slot - 1].kind != UOS_FREE)
      return 0;
    slot = pool->frames[slot - 1].next;
  }
  return !slot;
}

// Single CPU, interrupts masked. Both allocation and release cost a constant
// number of list operations. The initial allocation also clears loader data.
static inline enum uos_vm_result uos_take(struct uos_pool *pool, uint8_t owner, enum uos_kind kind,
                                          struct uos_ref *out) {
  if (!owner || kind <= UOS_FREE || kind >= UOS_RETIRED || !out || out->slot || out->generation)
    return UOS_VM_INVALID;
  if (!uos_free_head_valid(pool))
    return UOS_VM_CORRUPT;
  if (!pool->available)
    return UOS_VM_NO_MEMORY;
  const uint16_t slot = pool->head;
  struct uos_frame *frame = &pool->frames[slot - 1];
  if (!frame->generation)
    uos_scrub(pool, slot);
  pool->head = frame->next;
  --pool->available;
  frame->next = 0;
  frame->owner = owner;
  frame->kind = (uint8_t)kind;
  out->slot = slot;
  out->generation = ++frame->generation;
  return UOS_VM_OK;
}

// A caller must remove every user mapping and flush its translations before
// release. Generation overflow permanently retires the slot instead of wrapping.
static inline int uos_release(struct uos_pool *pool, uint8_t owner, enum uos_kind kind,
                              struct uos_ref *ref) {
  if (!ref || !uos_owns(pool, *ref, owner, kind) || !uos_free_head_valid(pool) ||
      pool->available + pool->retired >= pool->count)
    return 0;
  struct uos_frame *frame = &pool->frames[ref->slot - 1];
  uos_scrub(pool, ref->slot);
  frame->owner = 0;
  if (frame->generation == __UINT32_MAX__) {
    frame->kind = UOS_RETIRED;
    ++pool->retired;
  } else {
    frame->kind = UOS_FREE;
    frame->next = pool->head;
    pool->head = ref->slot;
    ++pool->available;
  }
  ref->slot = 0;
  ref->generation = 0;
  return 1;
}

static inline uint64_t uos_physical(const struct uos_pool *pool, struct uos_ref ref) {
  return pool->frames[ref.slot - 1].physical;
}
