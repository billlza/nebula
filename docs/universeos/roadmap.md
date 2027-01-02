# UniverseOS and Nebula roadmap

UniverseOS is staged and evidence-gated. The current development path connects
Nebula source to a freestanding x86-64 image. Hosted package examples remain
useful regression fixtures for the compiler. No application UI is required to
boot or verify the operating system.

## Current language and boot work

- Preserve the hosted C++23 production backend and its strict regression suite.
- Check the exact `x86_64-unknown-none` target with `--panic trap`. Keep port I/O
  explicit in `unsafe` and reject unsupported operations before object emission.
- Verify both `kernel.nb` and `task.nb` through audited relocatable objects, the
  C and assembly adapter, high-half ELF, BIOS image and QEMU guest using the
  [boot experiment](qemu_boot_hello.md).
- Exercise the [scalar ABI and process contract](x86_64_guest.md) with separate
  address spaces, a physical frame pool, APIC preemption and six user services.
- Require separate evidence for valid and exhausted bootstrap memory, malformed
  transfers, link layout, image integrity, exact serial output and termination.
  Preserve the compiler's normal hosted behavior on every platform.

## Next operating system milestones

1. Define the general freestanding ABI and startup contract under `UOS-ABI-002`
   and `UOS-CORE-002`. Pin the remaining host dependencies and test rollback
   before promoting the boot gates.
2. Move beyond the 256-frame bootstrap arena. Define loader handback, sparse
   physical memory, larger address spaces and explicit allocation accounting.
3. Exercise a second independently linked user image, generation-safe process
   identifiers, process creation and a bounded restart policy. Keep individual
   faults, resource exhaustion and a supervisor failure separately observable.
4. Qualify independent recovery and a minimal userspace on the guest. Keep
   [kernel boundary requirements](kernel_boundary.md) and
   [the gate registry](gate_registry.md) authoritative for each claim.

## Hosted regression fixtures

`examples/universe_control_plane` exercises service registry state and
desired-state transitions. Existing workspace, package, service and thin-host
examples exercise compiler compatibility. They run on their host OS. Their
results contribute no boot, native process isolation or recovery evidence.
