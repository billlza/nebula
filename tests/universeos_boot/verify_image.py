"""Check real image/run receipts, then require independent rejection of corrupted copies."""

from __future__ import annotations

import argparse
import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from universeos_boot.elf import HEADER, PAGE, SECTION, SEGMENT, inspect_kernel
from universeos_boot.link import LINK_MEMBERS, check_link
from universeos_boot.media import (
    IMAGE,
    LICENSES,
    SECTOR,
    SERIAL,
    checked_media,
    dual,
    read_iso,
    run_identity,
)
from universeos_boot.trace import inspect_trace
from universeos_boot.verified import (
    MIB,
    Rejected,
    archive,
    require,
    sha,
    snapshot,
    unpack,
)


def flip(data: bytes, pos: int) -> bytes:
    require(0 <= pos < len(data), "probe offset out of bounds")
    return data[:pos] + bytes([data[pos] ^ 1]) + data[pos + 1 :]


def rejects(check, reason: str, *args) -> None:
    try:
        check(*args)
    except Rejected as exc:
        require(reason in str(exc), f"expected {reason}, got {exc}")
        print(f"rejected {reason}")
        return
    raise Rejected(f"accepted corruption: {reason}")


def exercise_elf(elf: bytes) -> None:
    # Change the object itself below the transport layer. A checksum failure
    # in a wrapping archive would not exercise ELF policy.
    sh = HEADER.unpack_from(elf)[6]
    req = SECTION.unpack_from(elf, sh + 5 * SECTION.size)[4]
    task = SECTION.unpack_from(elf, sh + 4 * SECTION.size)[4]
    for offset, reason in (
        (16, "identity"),
        (24, "identity"),
        (56, "program header"),
        (62, "section header"),
        (HEADER.size, "load mapping"),
        (HEADER.size + SEGMENT.size + 16, "load mapping"),
        (PAGE - 1, "hidden data"),
        (task, "task jump"),
        (req, "request block"),
        (req + 48, "request block"),
        (req + 104, "request block"),
        (SECTION.unpack_from(elf, sh + 3 * SECTION.size)[4] + 2, "descriptor tables"),
        (req + 208, "request block"),
        (sh + 6 * SECTION.size + 32, "zero-fill range"),
        (elf.index(b"nebula_uos_v1_i_iii_next_ready\0"), "image ABI"),
        (elf.index(b"uos_image_limit\0"), "kernel boundary"),
        (elf.index(b"uos_spawn_batch\0"), "context transition"),
        (elf.index(b"__nebula_uos_payload_entry_v1\0"), "image ABI"),
    ):
        rejects(inspect_kernel, reason, flip(elf, offset))
    wx = bytearray(elf)
    wx[HEADER.size + 4] |= 2
    rejects(inspect_kernel, "load mapping", bytes(wx))


def exercise_iso(iso: bytes, kernel: bytes) -> None:
    catalog = struct.unpack_from("<I", iso, 17 * SECTOR + 71)[0] * SECTOR
    boot = struct.unpack_from("<I", iso, catalog + 40)[0] * SECTOR
    root = dual(iso, 16 * SECTOR + 158) * SECTOR
    directory = iso[root : root + SECTOR]

    def extent(name: bytes) -> int:
        return dual(directory, directory.index(name + b";1") - 33 + 2) * SECTOR

    for offset, reason in (
        (16 * SECTOR, "volume descriptors"),
        (16 * SECTOR + 80, "ISO numbers"),
        (17 * SECTOR + 7, "El Torito"),
        (catalog + 28, "validation entry"),
        (catalog + 32, "BIOS boot entry"),
        (root + 33, "directory alias"),
        (root + directory.index(b"kernel.elf;1"), "unexpected boot file"),
        (boot, "CD loader"),
        (boot + 8, "boot information table"),
        (extent(b"limine-bios.sys"), "second stage"),
        (extent(b"limine.conf"), "Limine configuration"),
        (extent(b"kernel.elf") + PAGE, "kernel in ISO"),
    ):
        rejects(read_iso, reason, flip(iso, offset), kernel)
    rejects(read_iso, "medium size", iso[:-1], kernel)


def exercise_trace(kernel: bytes, trace: bytes) -> None:
    summary = inspect_trace(kernel, trace)

    def field(name: bytes, n: int) -> bytes:
        return name + b"=" + f"{n:016x}".encode()

    root = field(b"CR3", summary["task_cr3"][0])
    rejects(inspect_trace, "non-ASCII CPU trace", kernel, b"\xff" + trace[1:])
    rejects(
        inspect_trace,
        "descriptor registers",
        kernel,
        trace.replace(
            b"00000067 00008900 DPL=0 TSS64-avl", b"00000087 00008900 DPL=0 TSS64-avl"
        ),
    )
    rejects(
        inspect_trace,
        "user entry",
        kernel,
        trace.replace(b"00affb00 DPL=3", b"00affb00 DPL=0"),
    )
    rejects(
        inspect_trace,
        "privileged execution",
        kernel,
        trace.replace(b"00af9b00 DPL=0", b"00af9b00 DPL=3"),
    )
    blocks = trace.splitlines(keepends=True)
    points = inspect_kernel(kernel)

    # Even a perfect copy of a real entry is invalid after a syscall.
    user = field(b"RIP", 0x400000)
    entered = field(b"RIP", points["uos_enter"])
    seen_call = False
    for start in range(0, len(blocks), 20):
        if root not in blocks[start + 15]:
            continue
        pc = blocks[start + 4]
        if pc.startswith(user):
            initial = blocks[start : start + 20]
        if pc.startswith(field(b"RIP", points["service_gate"])):
            seen_call = True
        if (
            seen_call
            and pc.startswith(field(b"RIP", points["timer_tick"]))
            and blocks[start - 16].startswith(entered)
        ):
            rejects(
                inspect_trace,
                "unexpected user restart",
                kernel,
                b"".join(blocks[:start] + initial + blocks[start:]),
            )
            break
    else:
        raise Rejected("missing post-syscall timer sample")

    def change_register(code: str, register: bytes) -> bytes:
        position = next(
            i
            for i, line in enumerate(blocks)
            if line.startswith(field(b"RIP", points[code]))
        )
        changed = blocks.copy()
        start = position - 4
        for index in range(start, position):
            offset = changed[index].find(register + b"=")
            if offset != -1:
                changed[index] = flip(changed[index], offset + len(register) + 16)
                return b"".join(changed)
        raise Rejected("missing probe register")

    for code, reg, reason in (
        ("uos_spawn_batch", b"RDI", "wrong process table"),
        ("uos_enter", b"RDI", "wrong register context"),
        ("uos_capture", b"RAX", "bad captured frame"),
        ("uos_enter", b"RSP", "supervisor restoration"),
    ):
        rejects(inspect_trace, reason, kernel, change_register(code, reg))
    require(root in trace, "missing first task root")
    rejects(
        inspect_trace,
        "shared address space",
        kernel,
        trace.replace(field(b"CR3", summary["task_cr3"][1]), root).replace(
            field(b"RSI", summary["task_cr3"][1]), field(b"RSI", summary["task_cr3"][0])
        ),
    )
    rejects(inspect_trace, "user entry", kernel, trace.replace(b"CPL=3", b"CPL=0", 1))
    rejects(
        inspect_trace,
        "user entry",
        kernel,
        trace.replace(b"RFL=00000202", b"RFL=00003202", 1),
    )
    rejects(
        inspect_trace,
        "paging control",
        kernel,
        trace.replace(b"CR0=80010019", b"CR0=80000019", 1),
    )
    rejects(
        inspect_trace,
        "wrong user fault",
        kernel,
        trace.replace(field(b"CR2", 0x410000), field(b"CR2", 0x420000)),
    )
    rejects(
        inspect_trace,
        "unexpected syscall transcript",
        kernel,
        trace.replace(field(b"RAX", 65535), field(b"RAX", 65534)),
    )
    rejects(
        inspect_trace,
        "truncated CPU trace",
        kernel,
        b"\n".join(trace.rstrip(b"\n").split(b"\n")[:-20]) + b"\n",
    )
    print(
        "verified",
        len(summary["task_cr3"]),
        "user roots,",
        summary["syscalls"],
        "calls,",
        summary["preemptions"],
        "preemptions with competing tasks",
    )


def verify(bundle: bytes, result: bytes) -> None:
    iso, kernel = checked_media(bundle)
    files, _ = unpack(bundle, "image", {IMAGE, "link.zip", *LICENSES})
    data, proof = unpack(result, "run", {"serial.txt", "cpu.log"})
    require(
        proof == run_identity(iso, bundle, kernel, data["cpu.log"])
        and data["serial.txt"] == SERIAL,
        "unbound run",
    )
    link = files["link.zip"]
    require(kernel == check_link(link), "kernel identity changed")
    objects, evidence = unpack(link, "link", LINK_MEMBERS)
    rejects(
        check_link,
        "object metadata",
        archive(
            "link",
            {
                **objects,
                "kernel.o": flip(objects["kernel.o"], len(objects["kernel.o"]) - 1),
            },
            evidence,
        ),
    )
    rejects(
        check_link,
        "boot sources",
        archive("link", objects, {**evidence, "sources": {}}),
    )
    rejects(
        check_link,
        "unbound user image",
        archive(
            "link", {**objects, "task.bin": flip(objects["task.bin"], 5)}, evidence
        ),
    )
    exercise_trace(kernel, data["cpu.log"])
    exercise_elf(kernel)
    exercise_iso(iso, kernel)
    print(f"verified kernel {sha(kernel)} image {sha(iso)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--run-sha256", required=True)
    args = parser.parse_args()
    if os.name != "posix":
        parser.error("boot transfer verification requires POSIX file operations")
    try:
        verify(
            snapshot(args.input, 16 * MIB, args.sha256),
            snapshot(args.run, 3 * MIB, args.run_sha256),
        )
    except (OSError, ValueError) as exc:
        sys.exit(f"boot verification failed: {exc}")
