#include "early_stack.h"

#define CHECK(condition)                                                                           \
  do {                                                                                             \
    if (!(condition))                                                                              \
      return __LINE__;                                                                             \
  } while (0)

int main(void) {
  const uint64_t low = UOS_LOW_LIMIT;
  const uint64_t page = UOS_PAGE_BYTES;
  const uint64_t size = UOS_STACK_BYTES;
  struct limine_hhdm_response mapping = {.offset = 0xffff800000000000ULL};
  struct limine_memmap_entry first = {0, low + size, LIMINE_MEMMAP_USABLE};
  struct limine_memmap_entry second = {low + size, size, LIMINE_MEMMAP_RESERVED};
  struct limine_memmap_entry third = {low + size * 2, size, LIMINE_MEMMAP_USABLE};
  struct limine_memmap_entry *entries[] = {&first, &second, &third};
  struct limine_memmap_response map = {.entry_count = 3, .entries = entries};
  volatile uint64_t base = 0;

  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_OK && base == low);
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_ALREADY_RESERVED && base == low);
  base = 0;
  first.length -= page;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_OK && base == third.base);
  base = 0;
  first.length = low;
  third.length = size - page;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_EXHAUSTED && !base);
  third.length = size;
  third.type = LIMINE_MEMMAP_BOOTLOADER_RECLAIMABLE;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_EXHAUSTED && !base);
  third.type = LIMINE_MEMMAP_ACPI_RECLAIMABLE;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_EXHAUSTED && !base);
  third.type = LIMINE_MEMMAP_USABLE;

  // Overlapping reserved entries are permitted, but their union must
  // never cover pages selected for a stack.
  first.type = LIMINE_MEMMAP_RESERVED;
  first.length = third.base;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_OK && base == third.base);
  base = 0;
  first.length++;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAP && !base);
  first.type = LIMINE_MEMMAP_USABLE;
  first.length = low + size;
  second.base--;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAP && !base);
  second.base++;
  third.base = low; // A bad later entry invalidates the earlier candidate.
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAP && !base);
  third.base = low + size * 2;
  third.length++;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAP && !base);
  third.length = 0;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAP && !base);
  third.length = __UINT64_MAX__;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAP && !base);
  third.length = size;
  entries[2] = 0;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAP && !base);
  entries[2] = &third;
  CHECK(uos_reserve_stack(0, &mapping, &base) == UOS_STACK_BAD_MAP && !base);
  CHECK(uos_reserve_stack(&map, 0, &base) == UOS_STACK_BAD_MAPPING && !base);
  CHECK(uos_reserve_stack(&map, &mapping, 0) == UOS_STACK_BAD_MAP);
  map.entry_count = UOS_MAX_MAP_ENTRIES + 1;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAP && !base);
  map.entry_count = 0;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAP && !base);
  map.entry_count = 3;
  map.revision = 1;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAP && !base);
  map.revision = 0;
  mapping.revision = 1;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAPPING && !base);
  mapping.revision = 0;
  mapping.offset++;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAPPING && !base);
  mapping.offset = 0;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAPPING && !base);
  mapping.offset = 0xffffffff80000000ULL;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAPPING && !base);
  mapping.offset -= low + size;
  CHECK(uos_reserve_stack(&map, &mapping, &base) == UOS_STACK_BAD_MAPPING && !base);
  return 0;
}
