# UniverseOS x86-64 guest contract

[Reproduce the boot experiment](qemu_boot_hello.md) on the pinned tool profile.
This document covers one Limine BIOS image on one QEMU x86-64 CPU. The operator
trusts the compiler, host tools, loader and supervisor. User programs can issue
invalid instructions, fault on memory accesses, submit malformed requests and
consume their CPU budget. The experiment checks that each such process can be
retired while other processes continue.

## Two executable domains

The compiler emits two independent, audited ELF64 relocatable objects from
[kernel.nb](../../boot/uos-x86_64-limine-v1/smoke/kernel.nb) and
[task.nb](../../boot/uos-x86_64-limine-v1/smoke/task.nb). Each has its own
`__nebula_uos_payload_entry_v1`. The task is linked separately at `0x400000`.
Its first instruction jumps to its entry. Code and constants must fit in one
4096-byte page. The remaining bytes are filled with `0xcc`. The supervisor
embeds these exact bytes as read-only data.

The C [Limine adapter](../../boot/uos-x86_64-limine-v1/smoke/limine_adapter.c)
owns `_start`, the GDT, IDT, TSS, page tables, timer, physical frames and
process bookkeeping. The [context switch](../../boot/uos-x86_64-limine-v1/smoke/context.h)
uses a fixed assembly sequence. Nebula implements the scheduling decision,
the COM1 driver, the user program and normal completion. C invokes these
two Nebula functions using the scalar ABI.

| Symbol | Function |
| --- | --- |
| `nebula_uos_v1_i_iii_next_ready` | Starting at an index, return the first set bit in a bounded circular scan of the ready mask, or -1 on failure. |
| `nebula_uos_v1_b_iiiiib_report` | Take the two transcript bytes, fault count, expiry count, normal exit count and preemption result. Send the receipt to COM1 and return success. |

The [scalar ABI](../../spec/language_reference.md#freestanding-scalar-exports)
uses System V integer registers. Each initial stack has RSP congruent to 8
modulo 16 at function entry. Calls use no red zone or floating-point registers.
The adapter requires four-level paging, supervisor write protection, NX, a
supported physical address width, the expected PAT and local xAPIC configuration.
It leaves CR4.PCIDE and PGE clear, sets CR0.TS and uses no global page entries.
The guest supports neither floating-point context switching nor another CPU.

## Physical frames and address spaces

The loader supplies the initial higher-half direct map. The supervisor validates
the sorted memory map before reserving a 64 KiB stack. It checks the loaded
image against the executable memory records and collects at most 256 usable
4 KiB frames. Low firmware memory, loader pages, reserved holes, the initial
stack, the executable image and the APIC are excluded. A physical range outside
the CPU's address width is rejected even after the pool has filled.

[Frame handles](../../boot/uos-x86_64-limine-v1/smoke/frames.h) carry a slot
and generation. Every operation checks the owner and role. A free-list pop or
push takes constant work plus clearing at most one page. Fresh frames are
zeroed before use. Release scrubs the entire frame before making it available.
The maximum generation retires the frame. Invalid list state is a supervisor
error. Only a valid empty pool or a full user quota gives the caller an
allocation error.

[Four-level page tables](../../boot/uos-x86_64-limine-v1/smoke/paging.h)
replace the loader's mappings. The kernel has a separate CR3. Each process
uses a private root and private lower-level tables for its user half. All
processes share the same supervisor-only high branch and one immutable user
text page. Addresses below are virtual. Upper bounds are exclusive.

| Address or range | Access | Purpose |
| --- | --- | --- |
| `0x400000..0x401000` | User RX | Identical task code and constants |
| `0x410000..0x418000` | User RW, NX when allocated | Eight anonymous pages per process |
| `0x5fd000..0x5fe000` | Unmapped | User stack guard |
| `0x5fe000..0x600000` | User RW, NX | Two private stack pages |
| `0xffffffff80000000` and above | Supervisor RX, R/NX, RW/NX by segment | Kernel text, constants and data |
| `0xffffffff80030000..0xffffffff80040000` | Supervisor RW, NX | Main stack with lower guard |
| `0xffffffff8004c000..0xffffffff80050000` | Supervisor RW, NX | Privilege transition stack with lower guard |
| `0xffffffff80080000..0xffffffff80180000` | Supervisor RW, NX | Pool slots, limited to frames actually collected |
| `0xffffffff801ff000` | Supervisor RW, NX, uncached | Local APIC |

The kernel root has no user branch. On a trap the assembly stub saves 15 general
registers plus the normalized vector and error code and the five-word IRETQ
frame. It restores the kernel CR3 and the supervisor stack before C touches a
task's memory. The kernel verifies the source stack and saved selectors.
Only arithmetic flags survive. IF and the fixed bit are set for user return.
The dispatcher checks the user PC, stack, page-table links and access bits
before resuming. An active address space cannot be released. Dropping an
inactive space clears mappings before freeing their frames. Reloading CR3
discards the old translations under the required CPU configuration.

## User gate v1

Only vector `0x80` permits a user software interrupt. `uos_syscall(number, arg)`
uses `int $0x80` with the service number in RAX, one argument in RDI and
a signed `Int` result in RAX. Other general registers are restored. The
compiler treats the instruction as a memory and condition-code barrier.
Numbers must be literal integers in 0 through 65535 in Nebula source.
Unsupported numbers return -38. The guest and its embedded user image are
versioned together. There is no dynamic ABI negotiation.

| Number | Request | Result |
| --- | --- | --- |
| 0 | Get process ID, argument 0 | ID 1 through 9 |
| 1 | Yield, argument 0 | 0 after rescheduling |
| 2 | Exit with status 0 through 255 | Normal termination without a user return |
| 3 | Allocate one zeroed page, argument 0 | Lowest free virtual page address or -12 |
| 4 | Free one owned anonymous page by base address | 0 on success, -22 for an invalid or repeated free |
| 5 | Append a record from an owned anonymous page | Number of bytes copied, -14 for an invalid span, -22 for an invalid length or -28 for a full transcript |

Invalid scalar arguments return -22. A write record is 16 bytes, aligned to
8 and contained in one live page. Its first little-endian word holds a length
from 1 to 8. The second holds the data bytes in increasing address order.
The [dispatcher](../../boot/uos-x86_64-limine-v1/smoke/dispatch.h) checks the
complete range, owner, generation, role and leaf permissions before reading
through the kernel's physical mapping. It appends to a 64-byte per-task buffer.
COM1 is accessible to the supervisor only.

## Scheduling and failure evidence

The [run queue](../../boot/uos-x86_64-limine-v1/smoke/runqueue.h) holds nine
slots. Each address space costs four table frames and two stack frames before
heap allocations. The workload needs 79 pool frames at peak, including eight
permanent kernel frames, 54 initial user frames and 17 concurrent heap pages.
The [pressure check](../../boot/uos-x86_64-limine-v1/smoke/workload.h) holds
frames until only 53 are available. The first batch must roll back all partial
state. Held pages are released and checked for zeroing before the second batch.

A local APIC timer delivers vector 64 while a task runs. The kernel acknowledges
it on its own root. Each yield or tick rotates the cursor. Sixteen ticks or a
request beyond 256 calls expires the task. A tick budget measures delivered
interrupts, with no promised wall-clock timeslice. The supervisor validates
each scheduling result before entering ring 3.

| Process | Required result |
| --- | --- |
| 1 | CPU loop, preemption with another runnable process and eventual timer expiry |
| 2 and 3 | Same virtual addresses with independent contents across yield. Each verifies word operations, page quota, invalid operations, zeroed reuse and a successful write. Both exit 0. |
| 4 | Privileged port input causes a general protection fault |
| 5 | Supervisor read causes a protection fault at the kernel base |
| 6 | Write to immutable user text causes a protection fault |
| 7 | Read after free faults on the unmapped page |
| 8 | Stack guard read faults |
| 9 | Dynamic unaligned word access traps before the load |

Before reporting success the workload checks the expected vectors, page fault
codes and addresses, both outputs, empty ready set, cleared ownership and the
complete free-list accounting. A supervisor exception or inconsistent kernel
state stops the guest. The separate [trace reader](../../tests/universeos_boot/trace.py)
replays scheduling and checks the hardware register observations independently
of the serial transcript. It can recognize an interrupt before the first user
instruction retires. A duplicate entry after the first syscall is rejected.

This scope excludes arbitrary program loading, SMP, persistent services, full
capability enforcement, DMA, storage, networking, independent kernel restart
and physical hardware qualification. It supplies an experimental workload
for the [gate registry](gate_registry.md).
