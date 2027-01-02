// The adapter owns _start. Only the Nebula payload can emit the serial
// message or signal successful completion to the test machine.
#include "early_faults.h"
#include "workload.h"

_Static_assert(sizeof(void *) == 8 && sizeof(uint64_t) == 8, "x86-64 ABI");
_Static_assert(sizeof(struct limine_stack_size_request) == 56, "Limine stack ABI");
_Static_assert(sizeof(struct limine_hhdm_request) == 48 &&
                 sizeof(struct limine_memmap_request) == 48 &&
                 sizeof(struct limine_executable_address_request) == 48,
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
REQUEST("image")
static volatile struct limine_executable_address_request image = {
  .id = LIMINE_EXECUTABLE_ADDRESS_REQUEST_ID};
REQUEST("end") static volatile uint64_t end_marker[2] = LIMINE_REQUESTS_END_MARKER;

extern const uint8_t uos_readonly[], uos_readwrite[], uos_image_limit[];
extern void __nebula_uos_payload_entry_v1(void);
static struct uos_system machine;

// Only the smoke machine has this diagnostic device. No UART or heap needed.
__attribute__((noreturn)) static void boot_failure(int failure) {
  const uint8_t code = (uint8_t)failure;
  __asm__ __volatile__("outb %%al, $0xf4" : : "a"(code) : "memory");
  for (;;)
    __asm__ __volatile__("cli\n\thlt" : : : "memory", "cc");
}

// The bootloader mappings and stack cease to be valid at the CR3 handoff.
// This is also the return boundary for every interrupt from user mode.
__attribute__((used, noreturn)) static void uos_kernel(void) {
  machine.pool.direct = 0;
  machine.pool.window = UOS_WINDOW;
  const unsigned initial = machine.pool.available;
  if (!uos_audit_pool(&machine.pool) ||
      uos_root() != uos_physical(&machine.pool, machine.kernel.tree.tables[0]))
    boot_failure(UOS_BAD_TABLES);
  int result = uos_pressure_probe(&machine, initial);
  if (result == 0)
    result = uos_spawn_batch(&machine);
  if (result == 0)
    result = uos_run(&machine);
  if (result == 0)
    result = uos_workload(&machine, initial);
  if (result)
    boot_failure(result);
  __nebula_uos_payload_entry_v1();
  __builtin_trap();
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

  const uint64_t limit = uos_physical_limit();
  if (!limit)
    boot_failure(UOS_BAD_MACHINE);
  const uint64_t extent = ((uint64_t)uos_image_limit - UOS_IMAGE_BASE + UOS_PAGE_BYTES - 1) &
                          ~(uint64_t)(UOS_PAGE_BYTES - 1);
  const struct limine_executable_address_response *loaded = image.response;
  const enum uos_memory_status memory = uos_prepare_frames(
    &machine.pool, memory_map.response, mapping, loaded, extent, cpu.stack_physical, limit);
  if (memory != UOS_MEMORY_OK)
    boot_failure(memory);
  const enum uos_vm_result vm =
    uos_build_kernel(&machine.pool, &machine.kernel, loaded->physical_base, cpu.stack_physical,
                     (unsigned)(((uint64_t)uos_readonly - UOS_IMAGE_BASE) / UOS_PAGE_BYTES),
                     (unsigned)(((uint64_t)uos_readwrite - UOS_IMAGE_BASE) / UOS_PAGE_BYTES),
                     (unsigned)(extent / UOS_PAGE_BYTES));
  if (vm != UOS_VM_OK)
    boot_failure(vm == UOS_VM_NO_MEMORY ? UOS_OUT_OF_FRAMES : UOS_BAD_TABLES);
  volatile uint64_t *words = (volatile uint64_t *)(mapping->offset + cpu.stack_physical);
  for (uint64_t i = 0; i < UOS_STACK_BYTES / sizeof(*words); ++i)
    words[i] = 0;

  const uint64_t root = uos_physical(&machine.pool, machine.kernel.tree.tables[0]);
  // Both operands are in registers. Neither a spill nor a reference to the
  // old C frame is permitted between changing the root and the first CALL.
  __asm__ __volatile__("movq %0, %%cr3\n\t"
                       "movq %1, %%rsp\n\t"
                       "xorl %%ebp, %%ebp\n\t"
                       "callq uos_kernel\n\tud2"
                       :
                       : "r"(root), "r"(UOS_KERNEL_TOP)
                       : "memory", "cc");
  __builtin_unreachable();
}
