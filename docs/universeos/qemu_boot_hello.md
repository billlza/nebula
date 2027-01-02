# UniverseOS x86-64 boot and isolation experiment

The opt-in Limine BIOS image runs a Nebula scheduler and nine ring-3 processes
on one emulated CPU. Read the [guest contract](x86_64_guest.md) for the ABI,
address map, page lifetimes, scheduling rules and six system calls.

A successful boot emits exactly 29 bytes on COM1, including both LFs, with
QEMU status 33 and empty stderr.

```text
AB 6 1
nebula-uos-boot-hello
```

`A` and `B` come from two processes with separate pages at the same virtual
addresses. Six tasks fault as expected. The timer expires one CPU-bound task.
The supervisor checks the outcomes, releases the task pages and validates
its free list before permitting the Nebula receipt and completion signal.

`UOS-BOOT-002` is experimental. `UOS-BOOT-001`, `UOS-BOOT-003`,
`UOS-BOOT-004` and `UOS-BOOT-005` remain planned in
[the gate registry](gate_registry.md). General ABI and runtime prerequisites,
complete tool provenance and release-host qualification remain open. The
recorded build uses `--emit freestanding-object` with a specific compiler snapshot.
The [experimental native emitter](../../spec/native_object.md) can compile both
guest sources independently. Its objects cannot substitute for that build receipt.

## What executes

1. The compiler emits [kernel.nb](../../boot/uos-x86_64-limine-v1/smoke/kernel.nb)
   and [task.nb](../../boot/uos-x86_64-limine-v1/smoke/task.nb) separately. Each
   object has its own payload entry. The kernel also exports two scalar functions
   to C. The user link has no external symbols, dynamic loader or writable section.
2. The C adapter owns `_start`. The kernel link places three page-separated load
   segments at `0xffffffff80000000` and embeds the linked user image in read-only
   data. The ELF reader checks the load mappings, entry and export identities,
   task bytes and padding, descriptor tables, process storage, zero-fill and
   exact Limine requests.
3. xorriso creates a BIOS El Torito ISO with fixed dates. A bounded independent
   reader checks catalog and file extents, loader bytes, boot information,
   configuration and embedded ELF. There is no Multiboot2 or UEFI fallback.
4. The adapter checks base revision 6, the requested stack, the memory map,
   direct map and executable location. It reserves a 64 KiB stack, constructs
   the kernel mappings and switches CR3 and RSP. The guest then checks rollback
   under physical memory pressure before running the complete process batch.
5. A privileged interrupt gate on vector 64 receives the periodic local APIC
   timer. Only the system call gate on vector 128 is user-callable. The TSS
   supplies a private entry stack, a 4 KiB emergency stack on IST1 and a
   separate 4 KiB double-fault stack on IST2. Exceptions from ring 3 terminate
   the affected task. A supervisor fault halts the machine. The design follows
   the [Intel system programming manuals](https://www.intel.com/content/www/us/en/developer/articles/technical/intel-sdm.html).
6. Nebula programs COM1, polls at most 100000 times per byte and uses port
   `0xf4` for the test machine's `isa-debug-exit` device. The adapter cannot
   emit the successful serial transcript or signal status 33.

## Failure checks

The normal harness first requires status 35 with no UART and no output. It then
requires the positive transcript on the same ISO with COM1, both without and
with CPU tracing. A reset, timeout, additional byte, missing newline or QEMU
diagnostic fails the run. The [status map](../../tests/universeos_boot/media.py)
distinguishes invalid loader responses (65–77), exhaustion (79), unsupported CPU
state (81), bad mappings (83), invalid scheduling or return (85, 87), wrong
task outcomes (89), incomplete reclamation (91) and timer failure (93).
Fatal supervisor traps signal 97, 99, 101, 103 or 105 independently of COM1.

Keep diagnostic variations in separate disposable trees and outside positive
receipts. The following comparisons use the same toolchain and guest policy.

| Change | Required observation |
| --- | --- |
| Limit collected frames to 78, then 79 | Status 79, then full completion with the minimal pool |
| Raise `UOS_LOW_LIMIT` to 512 MiB with 256 MiB guest RAM | Status 73 before the payload |
| Disable NX on the QEMU CPU | Status 81 with no serial receipt |
| Add IOPL to an initial user frame or expose the kernel root entry to user mode | Status 87 before return to the task |
| Start each task by jumping to its stack | Nine ring-3 instruction-fetch faults at `0x5ffff8`, error `0x15`, status 89 |
| Clear RSP and issue `ud2` in the supervisor | Vector 6, IST1, status 97 |
| Mark gate 13 absent and load an out-of-range data selector | Vector 13 followed by 8, IST2, status 103 |
| Remove the exit device | Guest halts after serial output. The host deadline fails the run. |

## Inputs and trust

Use the same reviewed checkout at both stages. Run as an unprivileged user in private
directories with trusted parent paths. Each command publishes a new ZIP by a
no-replace hard link. Give each invocation a fresh output name. A failure produces
a nonzero result. An existing output never counts as fresh evidence. Publication
covers process-level errors on a local filesystem, with no power-loss guarantee.

The [tool profile](../../tests/universeos_boot/tools.json) binds each transfer to
the [protocol manifest](../../boot/uos-x86_64-limine-v1/contract.manifest), the
[vendored protocol](https://github.com/Limine-Bootloader/limine-protocol/blob/877c2d4c50e170575f8b8e7fbf7b8fa89b1dc157/PROTOCOL.md)
and stage-specific tool digests. The scripts perform no download or global install.

- Link on macOS arm64 with a locally verified Nebula build, the pinned clang++ and
  rust-lld (GNU driver mode). Supply regular files for the tools. The adapter uses a
  local fixed-width header under `-nostdinc`, the same restricted System V ABI as the
  payload and no red zone, x87, MMX or SSE.
- Assemble and run on Ubuntu 26.04 aarch64. Use the
  [Limine v12.12.0 release](https://github.com/Limine-Bootloader/Limine/releases/tag/v12.12.0)
  archive `limine-binary.tar.gz`. Verify the archive digest against `limine.sha256`.
  Fetch the exact arm64 or all-architecture `guest.packages` versions from a trusted
  signed distribution archive. Verify each package SHA-256 against the profile
  before `dpkg-deb -x` into one empty private prefix. Set `TOOLS` to its `usr`
  directory. The harness checks staged executables, selected shared libraries and
  firmware. The image bundle includes Limine's LICENSE and 3RDPARTY.md.
- Host OS, system libraries, platform loader, Python and the trusted toolchain remain
  in the trust boundary. The process runner bounds cooperative tools. It provides no
  isolation for a malicious host tool. Supply each expected SHA-256 independently
  from the trusted build or the previous step's receipt, including across hosts.
  A checksum delivered by an untrusted image supplier cannot authenticate that image.
  Never boot arbitrary images.

## Reproduce

Run from the repository root with a current supported Python 3. Use the compiler
digest recorded by the strict local build for `NEBULA_SHA`. Set `CLANG` and `LLD`
to the actual pinned executables. The input compiler and tools are copied and
checked before execution.

```sh
python3 -IB -W error tests/universeos_boot/smoke.py link \
  --input build/nebula --sha256 "$NEBULA_SHA" --clang "$CLANG" --lld "$LLD" \
  --out link.zip
```

Move `link.zip` to the image host and use the digest printed by the link command
for `LINK_SHA`. Use the image and run digests printed by their respective commands
for `IMAGE_SHA` and `RUN_SHA`.

```sh
python3 -IB -W error tests/universeos_boot/smoke.py image \
  --input link.zip --sha256 "$LINK_SHA" --tools "$TOOLS" \
  --limine limine-binary.tar.gz --out image.zip
python3 -IB -W error tests/universeos_boot/smoke.py run \
  --input image.zip --sha256 "$IMAGE_SHA" --tools "$TOOLS" --out run.zip
python3 -IB -W error tests/universeos_boot/verify_image.py \
  --input image.zip --sha256 "$IMAGE_SHA" --run run.zip --run-sha256 "$RUN_SHA"
```

`run` uses Q35 under TCG, 256 MiB RAM, no network, no host filesystem
share, no interactive monitor, a private firmware directory, a seccomp policy
and a 15-second deadline per invocation. See [link.py](../../tests/universeos_boot/link.py)
and [media.py](../../tests/universeos_boot/media.py) for the exact arguments.

Each transfer contains a version 2 `receipt.json`. The traced run filters
hardware state to the linked transition addresses. The trace has a 2 MiB
file limit. The [independent replay](../../tests/universeos_boot/trace.py)
checks task identity, separate CR3 roots, privilege changes, register frames,
scheduling, syscall arguments, fault addresses and both scalar calls. A timer
can interrupt an initial user entry before the first instruction retires.
A repeated entry requires a timer observation with pristine registers and no
previous syscall for that task.

`verify_image.py` validates the chain, then modifies copies of the real transfer,
ELF, ISO and CPU trace in memory and requires rejection. It never boots
a modified copy. Compare `kernel.o`, `task.o`, `task.bin`, `task_image.o`,
`limine_adapter.o`, `kernel.elf` and `universeos.iso` across fresh builds.
The private compiler path contributes to `build_inputs_sha256`. Separate link
directories can produce different metadata even when the boot bytes match.
Repeated assembly from the same link transfer must reproduce the complete
image bundle. Interrupt timing and trace bytes can vary between boots.

## Regression and support boundary

`BLD-030` builds the real adapter and both Nebula inputs on supported hosts.
`BLD-033` checks scalar exports, the syscall gate and word operations.
`TST-422` checks stack reservation and bounded transfers. `TST-426` and
`TST-427` exercise the frame allocator, page tables, dispatcher and run queue
against aligned host memory. Only the three opt-in stages produce a QEMU run.

This workload covers one compiled image. A general userspace, stable kernel
ABI, persistent recovery, driver framework, storage, networking and physical
hardware qualification remain open under [the kernel boundary](kernel_boundary.md).
