#pragma once

#include "limine.h"

// Bootstrap CPU only. The loader's stack remains reserved through the handoff.
// Never recycle low firmware memory, loader storage, ACPI or module pages.
enum {
  UOS_PAGE_BYTES = 4096,
  UOS_STACK_BYTES = 16 * UOS_PAGE_BYTES,
  UOS_LOW_LIMIT = 1024 * 1024,
  UOS_MAX_MAP_ENTRIES = 4096
};

enum uos_boot_result {
  UOS_STACK_OK = 0,
  UOS_BAD_PROTOCOL = 0x20,
  UOS_STACK_ALREADY_RESERVED = 0x21,
  UOS_STACK_BAD_MAP = 0x22,
  UOS_STACK_BAD_MAPPING = 0x23,
  UOS_STACK_EXHAUSTED = 0x24
};

// Validate the entire sorted map before committing the reservation. Limine
// permits overlap between certain reserved regions, never with usable or
// bootloader-reclaimable memory. Track both high-water marks in a single pass.
static inline enum uos_boot_result uos_reserve_stack(const struct limine_memmap_response *map,
                                                     const struct limine_hhdm_response *mapping,
                                                     volatile uint64_t *reserved) {
  const uint64_t image_floor = 0xffffffff80000000ULL;
  const uint64_t page_mask = UOS_PAGE_BYTES - 1;
  if (!reserved || !map || map->revision != 0 || !map->entries || !map->entry_count ||
      map->entry_count > UOS_MAX_MAP_ENTRIES)
    return UOS_STACK_BAD_MAP;
  if (*reserved)
    return UOS_STACK_ALREADY_RESERVED;
  if (!mapping || mapping->revision != 0 || (mapping->offset & page_mask) ||
      mapping->offset < 0xffff800000000000ULL || mapping->offset >= image_floor)
    return UOS_STACK_BAD_MAPPING;

  const uint64_t capacity = image_floor - mapping->offset;
  uint64_t previous = 0, covered = 0, exclusive_end = 0, chosen = 0;
  for (uint64_t i = 0; i < map->entry_count; ++i) {
    const struct limine_memmap_entry *entry = map->entries[i];
    if (!entry || entry->base < previous || !entry->length ||
        entry->length > __UINT64_MAX__ - entry->base || entry->base < exclusive_end)
      return UOS_STACK_BAD_MAP;
    const uint64_t end = entry->base + entry->length;
    if (entry->type == LIMINE_MEMMAP_USABLE ||
        entry->type == LIMINE_MEMMAP_BOOTLOADER_RECLAIMABLE) {
      if (entry->base < covered || ((entry->base | end) & page_mask))
        return UOS_STACK_BAD_MAP;
      exclusive_end = end;
    }
    previous = entry->base;
    if (end > covered)
      covered = end;
    if (entry->type != LIMINE_MEMMAP_USABLE)
      continue;
    if (end > capacity)
      return UOS_STACK_BAD_MAPPING;
    const uint64_t start = entry->base < UOS_LOW_LIMIT ? UOS_LOW_LIMIT : entry->base;
    if (!chosen && start < end && end - start >= UOS_STACK_BYTES)
      chosen = start;
  }
  if (!chosen)
    return UOS_STACK_EXHAUSTED;
  *reserved = chosen;
  return UOS_STACK_OK;
}
