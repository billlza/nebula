# UniverseOS x86-64 serial boot experiment

The repository contains an opt-in Limine BIOS experiment. It runs a Nebula `@entry`
payload from a linked high-half ELF on a single emulated x86-64 CPU. The acceptance
signal is exactly 22 bytes on COM1, including one LF, plus QEMU status 33 and empty
stderr. The guest has no network device, host filesystem share or interactive monitor.

```text
nebula-uos-boot-hello
```

This is a repository experiment. `UOS-BOOT-002` is experimental. `UOS-BOOT-001`,
`UOS-BOOT-003`, `UOS-BOOT-004` and `UOS-BOOT-005` remain planned in
[the gate registry](gate_registry.md). General ABI and runtime prerequisites,
complete tool provenance and release-host qualification remain open. The ordinary
CLI still stops at an audited relocatable object for `--emit freestanding-object`.

## What executes

1. The Nebula compiler typechecks the [payload](../../boot/uos-x86_64-limine-v1/smoke/kernel.nb),
   validates reachable NIR, and emits an include-free translation unit for the pinned
   clang bootstrap. The object owns `__nebula_uos_payload_entry_v1`.
2. A C adapter owns `_start`. It checks Limine base revision 6 and the requested
   loader stack, memory map and higher-half direct map. Before entering the payload it
   validates the entire sorted map (at most 4096 entries), reserves one 64 KiB stack
   above the first MiB from usable pages, zeroes it and switches RSP. Invalid,
   overlapping usable regions and exhaustion trap before the payload. Protocol
   pointers and initial mappings come from the trusted loader. This reservation
   belongs to the bootstrap CPU only. There is no heap, guard page or page recycler.
3. The linker script separates executable, read-only and writable data onto different
   pages starting at `0xffffffff80000000`. The ELF reader checks entry ownership,
   section bounds, program headers, permissions, zero-fill and Limine request bytes.
4. xorriso creates a BIOS El Torito ISO with fixed dates. A bounded independent reader
   checks the boot catalog, extents, boot information table, bootloader bytes,
   configuration and embedded ELF. Neither Multiboot2 nor UEFI is a fallback.
5. Nebula initializes COM1, polls at most 100000 times per byte, writes the literal
   and signals `isa-debug-exit` on port `0xf4`. The harness first boots with no UART
   and requires status 35 with no output. It then boots the same medium with COM1
   and requires status 33 with the exact line. A reset, a timeout, any diagnostic,
   any extra byte or a missing newline fails the run. The adapter contains no
   serial message or success write.
   It can report unsupported loader responses (65), duplicate reservation (67),
   invalid memory map (69), invalid direct mapping (71) and exhausted stack
   space (73) independently of COM1. A missing exit device leaves the guest
   halted. The host deadline treats that outcome as a failure.

## Early exception boundary

The [bootstrap CPU state](../../boot/uos-x86_64-limine-v1/smoke/early_faults.h)
owns a ring-0 GDT, a TSS and 32 interrupt gates. The first interrupt stack
table entry uses a 4 KiB emergency stack. The double-fault gate uses a different
4 KiB stack. Both are in the kernel's zero-fill segment and independent of the
64 KiB normal stack reservation. The ELF reader checks both descriptor pointers
and limits. The layout follows the 64-bit exception handling and task state
sections in the [Intel system programming guide](https://www.intel.com/content/dam/www/public/us/en/documents/manuals/64-ia-32-architectures-software-developer-system-programming-manual-325384.pdf).

Handlers report invalid opcode or a Nebula trap (97), general protection (99),
page fault (101), double fault (103) or other exceptions (105), then halt.
They do not allocate, call the payload, use COM1 or resume the failing instruction.
Maskable interrupts stay disabled. The fault boundary starts after loading the
descriptor tables. Loader failures before that point, corrupted mappings,
concurrent faults and recovery after a crash require separate work.

For negative checks, build each variation in a **separate disposable checkout**
on both hosts, with the normal verifier unchanged. Keep failed runs out of the
positive receipt set. A CPU trace at `_start`, the payload and the exception
symbols can distinguish an emergency stack switch from a reset.

| Change in the disposable copy | Required observation |
| --- | --- |
| Raise `UOS_LOW_LIMIT` to 512 MiB with the 256 MiB guest | Status 73 before payload entry |
| Clear RSP and issue `ud2` immediately before the payload call | Vector 6, IST1, status 97 |
| Mark gate 13 absent and load an out-of-range data selector | Vector 13 followed by 8, IST2, status 103 |
| Initialize the literal offset from a ready COM1 status or send `byte + status * 2` | Bounds trap before the first data byte |
| Change only `hello` to `probe` in `kernel.nb` | Different serial line, identical adapter, rejected transcript |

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

`run` uses one Q35 CPU under TCG, 256 MiB RAM, a private firmware directory,
a seccomp policy and a 15-second deadline per QEMU invocation. See the exact argument lists in
[link.py](../../tests/universeos_boot/link.py) and
[media.py](../../tests/universeos_boot/media.py). Every archive contains
`receipt.json`. Verification cross-checks the transcript, command, image and
preceding bundle, then mutates copies of the real ELF and ISO in memory to test
the rejection paths. It never boots a mutated copy.

Repeat each stage with a fresh output path. Compare `kernel.o`, `limine_adapter.o`,
`kernel.elf` and `universeos.iso` byte for byte. The compiler metadata includes the
private toolchain path in `build_inputs_sha256`. Independent link directories can
therefore produce different metadata and enclosing receipts for identical boot
bytes. Repeated assembly from the same link transfer must reproduce the entire
image bundle.

## Regression and support boundary

`BLD-030` exercises target diagnostics, the real adapter and supported-host object emission.
`TST-422` exercises the actual reservation code and transfer rejection paths.
Running the standard contracts alone provides no QEMU result. The three opt-in
stages above are required for a guest receipt. Removing the experimental bundles
and omitting these stages leaves hosted CLI and service behavior unchanged.

The experiment supplies no general freestanding runtime, device framework, IRQ
routing, page-table ownership, scheduler, syscall ABI, process isolation, persistent
storage, independent recovery or physical machine qualification. Those require
separate evidence under [the kernel boundary](kernel_boundary.md).
