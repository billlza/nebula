"""Create and re-read one BIOS El Torito layout, without mounting an image."""

from __future__ import annotations

import io
import platform
import struct
import tarfile
from pathlib import Path

from .link import check_link
from .trace import LIMIT, inspect_trace, trace_args
from .verified import (
    BOOT,
    MIB,
    PROFILE,
    archive,
    execute,
    require,
    sha,
    snapshot,
    stage_executable,
    unpack,
)

SECTOR = 2048
IMAGE = "universeos.iso"
STAGE1 = "limine-bios-cd.bin"
STAGE2 = "limine-bios.sys"
CONFIG = "limine.conf"
LICENSES = ("LICENSE", "3RDPARTY.md")
SERIAL = b"AB 6 1\nnebula-uos-boot-hello\n"
# isa-debug-exit returns (value << 1) | 1. Zero also occurs on a guest reset.
GUEST_FAILURES = {
    0: "guest stopped without a completion signal",
    35: "COM1 transmit failed",
    65: "unsupported loader response",
    67: "stack already reserved",
    69: "invalid physical memory map",
    71: "invalid direct mapping",
    73: "insufficient usable memory for bootstrap stack",
    75: "invalid kernel image reservation",
    77: "invalid physical frame range",
    79: "physical frame pool exhausted",
    81: "unsupported CPU or paging mode",
    83: "invalid kernel or task page tables",
    85: "invalid scheduler selection",
    87: "invalid supervisor return",
    89: "unexpected user process outcome",
    91: "incomplete address space reclamation",
    93: "missing preemption or APIC failure",
    97: "invalid opcode or Nebula trap",
    99: "general protection fault",
    101: "page fault",
    103: "double fault",
    105: "unhandled CPU exception",
}
MKISO = (
    "-no_rc",
    "-as",
    "mkisofs",
    "--modification-date=2026010100000000",
    "--set_all_file_dates",
    "2026010100000000",
    "-V",
    "UNIVERSEOS",
    "-r",
    "-iso-level",
    "3",
    "-b",
    STAGE1,
    "-no-emul-boot",
    "-boot-load-size",
    "4",
    "-boot-info-table",
    "-o",
    IMAGE,
    "tree",
)
QEMU = (
    "-M",
    "q35,accel=tcg",
    "-cpu",
    "qemu64",
    "-smp",
    "1",
    "-m",
    "256M",
    "-nodefaults",
    "-no-user-config",
    "-display",
    "none",
    "-monitor",
    "none",
    "-nic",
    "none",
    "-no-reboot",
    "-L",
    "rom",
    "-bios",
    "bios-256k.bin",
    "-device",
    "VGA,romfile=vgabios-stdvga.bin",
    "-boot",
    "order=d",
    "-serial",
    "stdio",
    "-device",
    "isa-debug-exit,iobase=0xf4,iosize=4",
    "-sandbox",
    "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
    "-cdrom",
    IMAGE,
)
NO_COM1 = tuple("none" if arg == "stdio" else arg for arg in QEMU)


def limine_binaries(archive_path: Path) -> dict[str, bytes]:
    spec = PROFILE["limine"]
    data = snapshot(archive_path, 3 * MIB, spec["sha256"])
    result = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for name, digest in spec["members"].items():
            entry = tar.getmember("limine-binary/" + name)
            require(
                entry.isfile() and 0 < entry.size <= MIB, "invalid bootloader member"
            )
            with tar.extractfile(entry) as stream:
                body = stream.read()
            require(sha(body) == digest, "bootloader digest mismatch")
            result[name] = body
    return result


def dual(record: bytes, offset: int, width: int = 4) -> int:
    part = record[offset : offset + width * 2]
    require(
        len(part) == width * 2 and part[width:] == part[:width][::-1],
        "inconsistent ISO numbers",
    )
    return int.from_bytes(part[:width], "little")


def read_iso(data: bytes, kernel: bytes) -> None:
    """Check the exact boot catalog and the bytes actually stored in each file."""
    require(
        40 * SECTOR <= len(data) <= 8 * MIB and len(data) % SECTOR == 0,
        "bad medium size",
    )
    blocks = len(data) // SECTOR

    def block(i: int) -> bytes:
        require(0 <= i < blocks, "bad ISO sector")
        return data[i * SECTOR : (i + 1) * SECTOR]

    pvd, boot = block(16), block(17)
    require(
        pvd[:7] == b"\x01CD001\x01"
        and boot[:7] == b"\x00CD001\x01"
        and block(18)[:7] == b"\xffCD001\x01",
        "invalid volume descriptors",
    )
    require(
        pvd[40:72].rstrip() == b"UNIVERSEOS"
        and dual(pvd, 80) == blocks
        and dual(pvd, 128, 2) == SECTOR,
        "unexpected volume",
    )
    require(
        boot[7:39].rstrip(b"\0") == b"EL TORITO SPECIFICATION",
        "no El Torito descriptor",
    )
    catalog_lba = struct.unpack_from("<I", boot, 71)[0]
    catalog = block(catalog_lba)
    require(
        catalog[:2] == b"\x01\0"
        and catalog[30:32] == b"\x55\xaa"
        and sum(struct.unpack_from("<16H", catalog)) % 65536 == 0,
        "bad validation entry",
    )
    require(
        catalog[32:40] == bytes.fromhex("8800000000000400") and not any(catalog[44:]),
        "unexpected BIOS boot entry",
    )
    boot_lba = struct.unpack_from("<I", catalog, 40)[0]
    require(dual(pvd, 166) == SECTOR, "unexpected root directory size")
    root_lba = dual(pvd, 158)
    require(18 < root_lba < catalog_lba < boot_lba, "bad boot order")
    root = block(root_lba)
    expected = {"boot.catalog", "kernel.elf", STAGE1, STAGE2, CONFIG}
    files = {}
    occupied = set()
    aliases = [b"\0", b"\1"]
    pos = 0
    while pos < SECTOR and root[pos]:
        record = root[pos : pos + root[pos]]
        require(
            34 <= len(record) == root[pos]
            and record[1] == 0
            and record[26:28] == bytes(2)
            and dual(record, 28, 2) == 1
            and 33 + record[32] <= len(record),
            "bad directory record",
        )
        pos += len(record)
        raw = record[33 : 33 + record[32]]
        if aliases:
            require(
                raw == aliases.pop(0)
                and record[25] == 2
                and dual(record, 2) == root_lba
                and dual(record, 10) == SECTOR,
                "bad directory alias",
            )
            continue
        require(record[25] == 0 and raw.endswith(b";1"), "non-file directory entry")
        name = raw[:-2].decode("ascii")
        require(name in expected and name not in files, "unexpected boot file")
        lba, size = dual(record, 2), dual(record, 10)
        end = (size + SECTOR - 1) // SECTOR + lba
        require(
            size > 0
            and catalog_lba <= lba < end <= blocks
            and not occupied.intersection(range(lba, end)),
            "invalid or overlapping ISO extent",
        )
        occupied.update(range(lba, end))
        files[name] = (lba, data[lba * SECTOR : lba * SECTOR + size])
    require(not any(root[pos:]) and set(files) == expected, "incomplete root directory")
    require(
        files["boot.catalog"] == (catalog_lba, catalog),
        "catalog does not match directory",
    )
    require(files["kernel.elf"][1] == kernel, "kernel in ISO differs from audited ELF")
    require(
        files[CONFIG][1] == snapshot(BOOT / "smoke" / CONFIG, 4096),
        "unexpected Limine configuration",
    )
    pins = PROFILE["limine"]["members"]
    require(sha(files[STAGE2][1]) == pins[STAGE2], "wrong second stage")
    lba, cd = files[STAGE1]
    # The only permitted change to the pinned CD loader is the mkisofs boot
    # information table. Validate the patch before reconstructing the original.
    require(lba == boot_lba and len(cd) >= 64 and len(cd) % 4 == 0, "bad CD extent")
    total = sum(v[0] for v in struct.iter_unpack("<I", cd[64:])) & 0xFFFFFFFF
    require(
        cd[8:64] == struct.pack("<4I40x", 16, lba, len(cd), total),
        "invalid boot information table",
    )
    require(sha(cd[:8] + bytes(56) + cd[64:]) == pins[STAGE1], "wrong CD loader")


def stage_tool(work: Path, root: Path, name: str) -> tuple[str, Path]:
    require(
        platform.system() == "Linux" and platform.machine() == "aarch64",
        "pinned image and emulator tools require Linux aarch64",
    )
    pins = PROFILE["guest"][name]
    exe = work / name
    stage_executable(root / "bin" / name, exe, pins["sha256"])
    libraries = work / "lib"
    libraries.mkdir()
    for lib, digest in pins["libraries"].items():
        real = (root / "lib/aarch64-linux-gnu" / lib).resolve(strict=True)
        require(
            real.is_relative_to(root.resolve(strict=True)), "library escapes tool root"
        )
        stage_executable(real, libraries / lib, digest)
    return str(exe), libraries


def media_identity(link: bytes) -> dict:
    return {
        "link": sha(link),
        "command": list(MKISO),
        "config": sha(snapshot(BOOT / "smoke" / CONFIG, 4096)),
    }


def checked_media(bundle: bytes) -> tuple[bytes, bytes]:
    files, proof = unpack(bundle, "image", {IMAGE, "link.zip", *LICENSES})
    require(proof == media_identity(files["link.zip"]), "image inputs changed")
    for name in LICENSES:
        require(
            sha(files[name]) == PROFILE["limine"]["members"][name], "bad license file"
        )
    kernel = check_link(files["link.zip"])
    read_iso(files[IMAGE], kernel)
    return files[IMAGE], kernel


def check_image(bundle: bytes) -> bytes:
    return checked_media(bundle)[0]


def assemble(work: Path, root: Path, link: bytes, loader: Path) -> bytes:
    kernel = check_link(link)
    limine = limine_binaries(loader)
    tool, libs = stage_tool(work, root, "xorriso")
    tree = work / "tree"
    tree.mkdir()
    for name in (STAGE1, STAGE2):
        (tree / name).write_bytes(limine[name])
    (tree / "kernel.elf").write_bytes(kernel)
    (tree / CONFIG).write_bytes(snapshot(BOOT / "smoke" / CONFIG, 4096))
    execute(work, [tool, *MKISO], 30, libraries=libs)
    files = {IMAGE: snapshot(work / IMAGE, 8 * MIB), "link.zip": link}
    files.update({k: limine[k] for k in LICENSES})
    bundle = archive("image", files, media_identity(link))
    check_image(bundle)
    return bundle


def run_identity(image: bytes, bundle: bytes, kernel: bytes, trace: bytes) -> dict:
    return {
        "observed": inspect_trace(kernel, trace),
        "trace_command": [*QEMU, *trace_args(kernel)],
        "command": list(QEMU),
        "status": 33,
        "without_com1": {"command": list(NO_COM1), "status": 35, "serial_bytes": 0},
        "image": sha(image),
        "bundle": sha(bundle),
    }


def run_guest(work: Path, root: Path, bundle: bytes) -> bytes:
    image, kernel = checked_media(bundle)
    exe, libs = stage_tool(work, root, "qemu-system-x86_64")
    rom = work / "rom"
    rom.mkdir()
    for name, digest in PROFILE["guest"]["rom"].items():
        section = "qemu" if name == "kvmvapic.bin" else "seabios"
        (rom / name).write_bytes(
            snapshot(root / "share" / section / name, 2 * MIB, digest)
        )
    (work / IMAGE).write_bytes(image)
    # Require the same guest to notice a missing UART, before accepting its
    # positive signal. A reset or machine startup failure cannot satisfy this.
    execute(
        work,
        [exe, *NO_COM1],
        15,
        libraries=libs,
        status=35,
        serial=b"",
        failures=GUEST_FAILURES,
    )
    require(snapshot(work / IMAGE, 8 * MIB) == image, "boot medium changed")
    transcript = execute(
        work,
        [exe, *QEMU],
        15,
        libraries=libs,
        status=33,
        serial=SERIAL,
        failures=GUEST_FAILURES,
    )
    require(snapshot(work / IMAGE, 8 * MIB) == image, "boot medium changed")
    # Trace a separate invocation so instrumentation cannot replace the normal
    # boot. Bound QEMU's file output as well as its wall time and captured pipes.
    import resource

    prior = resource.getrlimit(resource.RLIMIT_FSIZE)
    cap = LIMIT if prior[0] == resource.RLIM_INFINITY else min(LIMIT, prior[0])
    resource.setrlimit(resource.RLIMIT_FSIZE, (cap, prior[1]))
    try:
        execute(
            work,
            [exe, *QEMU, *trace_args(kernel)],
            15,
            libraries=libs,
            status=33,
            serial=SERIAL,
            failures=GUEST_FAILURES,
        )
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, prior)
    require(snapshot(work / IMAGE, 8 * MIB) == image, "boot medium changed")
    trace = snapshot(work / "cpu.log", LIMIT)
    return archive(
        "run",
        {"serial.txt": transcript, "cpu.log": trace},
        run_identity(image, bundle, kernel, trace),
    )
