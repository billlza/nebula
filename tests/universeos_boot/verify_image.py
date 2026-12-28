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
    check_image,
    dual,
    read_iso,
    run_identity,
)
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
    for offset, reason in (
        (16, "identity"),
        (24, "identity"),
        (56, "program header"),
        (62, "section header"),
        (HEADER.size, "load mapping"),
        (HEADER.size + SEGMENT.size + 16, "load mapping"),
        (PAGE - 1, "hidden data"),
        (3 * PAGE, "request block"),
        (3 * PAGE + 48, "request block"),
        (3 * PAGE + 104, "request block"),
        (SECTION.unpack_from(elf, sh + 3 * SECTION.size)[4] + 2, "descriptor tables"),
        (sh + 5 * SECTION.size + 32, "zero-fill range"),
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


def verify(bundle: bytes, result: bytes) -> None:
    iso = check_image(bundle)
    files, _ = unpack(bundle, "image", {IMAGE, "link.zip", *LICENSES})
    data, proof = unpack(result, "run", {"serial.txt"})
    require(
        proof == run_identity(iso, bundle) and data["serial.txt"] == SERIAL,
        "unbound run",
    )
    link = files["link.zip"]
    kernel = check_link(link)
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
            snapshot(args.run, MIB, args.run_sha256),
        )
    except (OSError, ValueError) as exc:
        sys.exit(f"boot verification failed: {exc}")
