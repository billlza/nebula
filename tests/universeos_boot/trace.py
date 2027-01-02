"""Replay filtered x86 CPU state independently of the guest's serial output."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .elf import BASE, HEADER, PAGE, PAYLOAD, SECTION, inspect_kernel
from .verified import MIB, require

USER = 0x400000
HEAP = 0x410000
ENTRY_TOP = BASE + 80 * PAGE
KERNEL_TOP = BASE + 64 * PAGE
LIMIT = 2 * MIB
PICK = "nebula_uos_v1_i_iii_next_ready"
REPORT = "nebula_uos_v1_b_iiiiib_report"
CPU_SIZE = 12464
FIRST_CONTEXT = 4312
TASK_SIZE = 392
FAULTS = {
    4: ("general_protection", None),
    5: ("page_fault", BASE),
    6: ("page_fault", USER),
    7: ("page_fault", HEAP),
    8: ("page_fault", 0x5FD000),
    9: ("invalid_opcode", None),
}


def trace_args(kernel: bytes) -> tuple[str, ...]:
    points = sorted({USER, *inspect_kernel(kernel).values()})
    return (
        "-d",
        "cpu",
        "-dfilter",
        ",".join(f"0x{a:x}+1" for a in points),
        "-D",
        "cpu.log",
    )


@dataclass(frozen=True)
class Frame:
    pc: int
    root: int
    sp: int
    fault: int
    registers: dict[str, int]
    on_entry_stack: bool

    def arguments(self, *expected: int) -> bool:
        regs = ("RDI", "RSI", "RDX", "RCX", "R8", "R9")
        return all(self.registers[regs[i]] == arg for i, arg in enumerate(expected))


def records(data: bytes, cpu: int) -> list[Frame]:
    require(
        0 < len(data) <= LIMIT
        and data.endswith(b"\n")
        and data.count(b"\n") <= 20 * 1536,
        "trace extent",
    )
    require(data.isascii(), "non-ASCII CPU trace")
    lines = data.decode("ascii").split("\n")[:-1]
    require(
        len(lines) % 20 == 0 and all(0 < len(x) <= 128 for x in lines), "trace framing"
    )
    frames = []
    previous = None
    for i in range(0, len(lines), 20):
        block = lines[i : i + 20]
        regs = {}
        for line, group in zip(
            block,
            (
                ("RAX", "RBX", "RCX", "RDX"),
                ("RSI", "RDI", "RBP", "RSP"),
                ("R8", "R9", "R10", "R11"),
                ("R12", "R13", "R14", "R15"),
            ),
        ):
            rule = " ".join(f"{name:<3}=([0-9a-f]{{16}})" for name in group)
            row = re.fullmatch(rule, line)
            require(row is not None, "trace registers")
            regs.update((k, int(v, 16)) for k, v in zip(group, row.groups()))
        mode = re.fullmatch(
            r"RIP=([0-9a-f]{16}) RFL=([0-9a-f]{8}) \[[-A-Z]{7}\] CPL=([03]) II=0 A20=1 SMM=0 HLT=0",
            block[4],
        )
        ctrl = re.fullmatch(
            r"CR0=([0-9a-f]{8}) CR2=([0-9a-f]{16}) CR3=([0-9a-f]{16}) CR4=00000020",
            block[15],
        )
        require(mode is not None and ctrl is not None, "trace mode")
        pc, flags, level = (int(v, 16) for v in mode.groups())
        cr0, cr2, cr3 = (int(v, 16) for v in ctrl.groups())
        require(
            block[19] == "EFER=0000000000000d00"
            and cr0 == (0x80010011 if pc == BASE else 0x80010019)
            and 0 < cr3 < 1 << 32
            and cr3 % PAGE == 0,
            "paging control",
        )
        entry_stack = block[7] == "SS =0000 0000000000000000 00000000 00000000"
        if pc != BASE:
            require(
                block[12]
                == f"TR =0018 {cpu + 64:016x} 00000067 00008900 DPL=0 TSS64-avl"
                and block[13] == f"GDT=     {cpu + 8:016x} 00000037"
                and block[14] == f"IDT=     {cpu + 176:016x} 00000fff",
                "descriptor registers",
            )
            if pc == USER:
                require(
                    level == 3
                    and flags == 0x202
                    and block[6]
                    == "CS =0033 0000000000000000 ffffffff 00affb00 DPL=3 CS64 [-RA]"
                    and all(
                        block[index]
                        == f"{name} =002b 0000000000000000 ffffffff 00cff300 DPL=3 DS   [-WA]"
                        for index, name in (
                            (5, "ES"),
                            (7, "SS"),
                            (8, "DS"),
                            (9, "FS"),
                            (10, "GS"),
                        )
                    )
                    and regs["RSP"] == 0x5FFFF8
                    and not any(v for k, v in regs.items() if k != "RSP"),
                    "user entry",
                )
            else:
                require(
                    level == 0
                    and flags & ~0x8D5 == 2
                    and block[6]
                    == "CS =0008 0000000000000000 ffffffff 00af9b00 DPL=0 CS64 [-RA]"
                    and (
                        entry_stack
                        or block[7]
                        == "SS =0010 0000000000000000 ffffffff 00cf9300 DPL=0 DS   [-WA]"
                    ),
                    "privileged execution",
                )
        else:
            require(level == 0 and not flags & 0x3200, "loader entry")
        # QEMU can log the same architectural state twice at a TB boundary
        # when materializing lazy flags. The internal CCS/CCD line may differ.
        identity = block[:18] + block[19:]
        require(
            re.fullmatch("CCS=[0-9a-f]{16} CCD=[0-9a-f]{16} CCO=[A-Z0-9_]+", block[18]),
            "invalid condition state",
        )
        if identity != previous:
            frames.append(Frame(pc, cr3, regs["RSP"], cr2, regs, entry_stack))
            previous = identity
    return frames


def expected_calls(pid: int) -> list[tuple[int, int]]:
    calls = [(0, 0)]
    if pid in (2, 3):
        calls.extend(
            [
                (65535, 0),
                (5, BASE),
                *([(3, 0)] * 9),
                (1, 0),
                (4, HEAP),
                (4, HEAP),
                (5, HEAP),
                (3, 0),
                (5, HEAP + 4088),
                (5, HEAP),
                (2, 0),
            ]
        )
    if pid == 7:
        calls.extend([(3, 0), (4, HEAP)])
    return calls


def inspect_trace(kernel: bytes, trace: bytes) -> dict:
    points = inspect_kernel(kernel)
    section = HEADER.unpack_from(kernel)[6]
    cpu = SECTION.unpack_from(kernel, section + 6 * SECTION.size)[3]
    frames = records(trace, cpu)
    pos = 0

    def take(name: str | None = None) -> Frame:
        nonlocal pos
        require(pos < len(frames), "truncated CPU trace")
        row = frames[pos]
        pos += 1
        if name is not None:
            require(row.pc == points[name], f"missing CPU transition {name}")
        return row

    loader = take("_start")
    supervisor = take("uos_kernel")
    require(
        loader.root != supervisor.root
        and supervisor.sp == KERNEL_TOP - 8
        and not supervisor.on_entry_stack,
        "kernel stack or CR3 handoff",
    )

    def kernel_call(name: str) -> Frame:
        row = take(name)
        require(
            row.root == supervisor.root
            and not row.on_entry_stack
            and KERNEL_TOP - 65536 <= row.sp < KERNEL_TOP
            and row.sp % 16 == 8,
            "supervisor restoration",
        )
        return row

    # The first transaction deliberately runs out of physical frames
    # before the final stack page. Both calls must use the same system.
    for _ in range(2):
        require(
            kernel_call("uos_spawn_batch").arguments(cpu + CPU_SIZE),
            "wrong process table",
        )
    ready = (1 << 9) - 1
    cursor = 0
    tasks = {}
    first = set()
    interrupted_entry = set()
    ticks = [0] * 9
    calls = [[] for _ in ticks]
    preemptions = 0
    faults = []
    while ready:
        choose = kernel_call(PICK)
        require(choose.arguments(cursor, ready, 9), "scheduler arguments")
        for delta in range(9):
            index = (cursor + delta) % 9
            if ready & (1 << index):
                break
        pid = index + 1
        cursor = pid % 9
        while True:
            enter = kernel_call("uos_enter")
            require(
                enter.arguments(cpu + CPU_SIZE + FIRST_CONTEXT + index * TASK_SIZE),
                "wrong register context",
            )
            root = enter.registers["RSI"]
            if pid not in tasks:
                require(
                    root not in (loader.root, supervisor.root)
                    and root not in tasks.values(),
                    "shared address space",
                )
                tasks[pid] = root
            require(root == tasks[pid], "address space changed")
            gate = take()
            if gate.pc == USER:
                require(gate.root == root, "user root mismatch")
                require(
                    pid not in first or pid in interrupted_entry,
                    "unexpected user restart",
                )
                first.add(pid)
                gate = take()
            interrupted_entry.discard(pid)
            require(
                gate.root == root and gate.on_entry_stack, "wrong trap root or stack"
            )
            done = False
            rotate = True
            hardware = gate.pc == points["timer_tick"]
            if hardware or gate.pc == points["service_gate"]:
                require(gate.sp == ENTRY_TOP - 40, "privilege stack")
                saved_sp = ENTRY_TOP - 56
                if hardware:
                    # A timer can arrive after IRETQ but before the first
                    # instruction retires. Only a timer preserving the
                    # pristine registers before getpid can revisit USER.
                    if (
                        pid in first
                        and not calls[index]
                        and not any(v for k, v in gate.registers.items() if k != "RSP")
                    ):
                        interrupted_entry.add(pid)
                    ticks[index] += 1
                    if ready & ~(1 << index):
                        preemptions += 1
                    require(ticks[index] < 16 or pid == 1, "healthy task expired")
                    done = ticks[index] == 16
                else:
                    require(pid in first, "syscall before user entry")
                    op = gate.registers["RAX"]
                    calls[index].append((op, gate.registers["RDI"]))
                    rotate = op == 1
                    done = op == 2
            else:
                require(pid in first and pid in FAULTS, "unexpected task fault")
                name, addr = FAULTS[pid]
                require(
                    gate.pc == points[name] and (addr is None or gate.fault == addr),
                    "wrong user fault",
                )
                ist = cpu + 8368
                require(
                    gate.sp == ist - (40 if name == "invalid_opcode" else 48),
                    "exception stack",
                )
                saved_sp = ist - 56
                faults.append(pid)
                done = True
            saved = take("uos_capture")
            require(
                saved.root == root
                and saved.sp == saved_sp
                and saved.on_entry_stack
                and saved.fault == gate.fault
                and all(
                    saved.registers[k] == v
                    for k, v in gate.registers.items()
                    if k != "RSP"
                ),
                "bad captured frame",
            )
            if done:
                ready &= ~(1 << index)
            if done or rotate:
                break
    require(
        len(first) == len(tasks) == 9
        and ticks[0] == 16
        and preemptions
        and sorted(faults) == sorted(FAULTS),
        "insufficient isolation evidence",
    )
    require(
        calls == [expected_calls(i) for i in range(1, 10)],
        "unexpected syscall transcript",
    )
    require(kernel_call(REPORT).arguments(65, 66, 6, 1, 2, 1), "scalar ABI receipt")
    kernel_call(PAYLOAD)
    require(pos == len(frames), "trailing CPU events")
    return {
        "loader_cr3": loader.root,
        "kernel_cr3": supervisor.root,
        "task_cr3": [tasks[n] for n in range(1, 10)],
        "syscalls": sum(map(len, calls)),
        "timer_interrupts": ticks,
        "preemptions": preemptions,
        "faulted_tasks": faults,
    }
