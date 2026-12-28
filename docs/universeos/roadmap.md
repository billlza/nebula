# UniverseOS and Nebula roadmap

UniverseOS is staged and evidence-gated. The current development path connects
Nebula source to a freestanding x86-64 image. Hosted package examples remain
useful regression fixtures for the compiler. No application UI is required to
boot or verify the operating system.

## Current language and boot work

- Preserve the hosted C++23 production backend and its strict regression suite.
- Check the exact `x86_64-unknown-none` target with `--panic trap`. Keep port I/O
  explicit in `unsafe` and reject unsupported operations before object emission.
- Verify the path from `kernel.nb` through the audited relocatable object, C entry
  adapter, high-half ELF, BIOS image and QEMU guest using the
  [serial boot experiment](qemu_boot_hello.md).
- Require separate evidence for valid and exhausted bootstrap memory, malformed
  transfers, link layout, image integrity, exact serial output and termination.
  Preserve the compiler's normal hosted behavior on every platform.

## Next operating system milestones

1. Define the general freestanding ABI and startup contract under `UOS-ABI-002`
   and `UOS-CORE-002`. Pin the remaining host dependencies and test rollback
   before promoting the boot gates.
2. Extend the one-time bootstrap reservation to a bounded physical page allocator.
   Preserve firmware, loader, kernel and stack ownership and test recovery from
   exhaustion before reclaiming memory.
3. Establish faults, page tables, privilege transitions and resource accounting.
   Require a test showing a failed task cannot take down its supervisor before
   making any process-isolation claim.
4. Exercise independent recovery and a minimal userspace on the guest. Keep
   [kernel boundary requirements](kernel_boundary.md) and
   [the gate registry](gate_registry.md) authoritative for each claim.

## Hosted regression fixtures

`examples/universe_control_plane` exercises service registry state and
desired-state transitions. Existing workspace, package, service and thin-host
examples exercise compiler compatibility. They run on their host OS. Their
results contribute no boot, native process isolation or recovery evidence.
