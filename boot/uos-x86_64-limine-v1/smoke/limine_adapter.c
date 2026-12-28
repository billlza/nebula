// The adapter owns _start. Only the Nebula payload can emit the serial
// message or signal successful completion to the test machine.
#include "early_faults.h"

_Static_assert(sizeof(void *) == 8 && sizeof(uint64_t) == 8, "x86-64 ABI");
_Static_assert(sizeof(struct limine_stack_size_request) == 56, "Limine stack ABI");
_Static_assert(sizeof(struct limine_hhdm_request) == 48 &&
                 sizeof(struct limine_memmap_request) == 48,
               "Limine memory ABI");
_Static_assert(__builtin_offsetof(struct limine_stack_size_request, response) == 40,
               "Limine response slot");

#define REQUEST(part) __attribute__((used, aligned(8), section(".limine." part)))
REQUEST("start") static volatile uint64_t start_marker[4] = LIMINE_REQUESTS_START_MARKER;
REQUEST("base") static volatile uint64_t base_revision[3] = LIMINE_BASE_REVISION(6);
REQUEST("stack")
static volatile struct limine_stack_size_request stack = {.id = LIMINE_STACK_SIZE_REQUEST_ID,
                                                          .stack_size = UOS_STACK_BYTES};
REQUEST("map")
static volatile struct limine_memmap_request memory_map = {.id = LIMINE_MEMMAP_REQUEST_ID};
REQUEST("hhdm")
static volatile struct limine_hhdm_request direct_map = {.id = LIMINE_HHDM_REQUEST_ID};
REQUEST("end") static volatile uint64_t end_marker[2] = LIMINE_REQUESTS_END_MARKER;

// Only the smoke machine has this diagnostic device. Keep error codes in
// 0x20..0x24, disjoint from both payload outcomes. No UART or heap needed.
__attribute__((noreturn)) static void boot_failure(enum uos_boot_result failure) {
  const uint8_t code = (uint8_t)failure;
  __asm__ __volatile__("outb %%al, $0xf4" : : "a"(code) : "memory");
  for (;;)
    __asm__ __volatile__("cli\n\thlt" : : : "memory", "cc");
}

__attribute__((used, noreturn, section(".text.start"))) void _start(void) {
  if (!LIMINE_BASE_REVISION_SUPPORTED(base_revision) ||
      !LIMINE_LOADED_BASE_REVISION_VALID(base_revision) ||
      LIMINE_LOADED_BASE_REVISION(base_revision) != 6 || !stack.response ||
      stack.response->revision != 0)
    boot_failure(UOS_BAD_PROTOCOL);

  uos_install_fault_stacks();
  const struct limine_hhdm_response *mapping = direct_map.response;
  const enum uos_boot_result result =
    uos_reserve_stack(memory_map.response, mapping, &cpu.stack_physical);
  if (result != UOS_STACK_OK)
    boot_failure(result);

  const uint64_t base = mapping->offset + cpu.stack_physical;
  volatile uint64_t *words = (volatile uint64_t *)base;
  for (uint64_t i = 0; i < UOS_STACK_BYTES / sizeof(*words); ++i)
    words[i] = 0;

  // No C access to the old frame after RSP changes. The page-aligned top
  // satisfies SysV alignment before CALL pushes its eight-byte return slot.
  __asm__ __volatile__("movq %0, %%rsp\n\t"
                       "xorl %%ebp, %%ebp\n\t"
                       "callq __nebula_uos_payload_entry_v1\n\t"
                       "ud2"
                       :
                       : "r"(base + UOS_STACK_BYTES)
                       : "memory", "cc");
  __builtin_unreachable();
}
