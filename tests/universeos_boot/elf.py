"""Exact, bounded ELF policy for the x86-64 Limine serial experiment."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .verified import BOOT, MIB, PROFILE, require, snapshot

HEADER = struct.Struct("<16sHHIQQQIHHHHHH")
SEGMENT = struct.Struct("<IIQQQQQQ")
SECTION = struct.Struct("<IIQQQQIIQQ")
SYMBOL = struct.Struct("<IBBHQQ")
IDENT = b"\x7fELF\x02\x01\x01" + bytes(9)
BASE = 0xFFFFFFFF80000000
PAGE = 4096
ENTRY = "_start"
PAYLOAD = "__nebula_uos_payload_entry_v1"


def protocol_words() -> bytes:
    # Use the canonical contract already validated by the repository build.
    raw = snapshot(BOOT / "contract.manifest", 8192, PROFILE["contract"])
    fields = dict(row.split("=", 1) for row in raw.decode("ascii").splitlines())

    def words(prefix, count):
        return [int(fields[f"limine_{prefix}_qword_{n}"], 0) for n in range(count)]

    return struct.pack(
        "<28Q",
        *words("requests_start", 4),
        *words("base_revision", 2),
        int(fields["limine_base_revision_qword_2_initial"], 0),
        *words("request_common_magic", 2),
        # LIMINE_STACK_SIZE_REQUEST_ID, revision, response, requested stack.
        0x224EF0460A8E8926,
        0xE1CB0FC25F46EA3D,
        0,
        0,
        int(fields["minimum_boot_stack_bytes"]),
        *words("request_common_magic", 2),
        0x67CF3D9D378A806F,
        0xE304ACDFC50C3C62,
        0,
        0,
        *words("request_common_magic", 2),
        0x48DCF1CB8AD2B852,
        0x63984E959A98244B,
        0,
        0,
        *words("requests_end", 2),
    )


@dataclass(frozen=True)
class Section:
    name: int
    kind: int
    flags: int
    addr: int
    offset: int
    size: int
    link: int
    info: int
    alignment: int
    stride: int

    def contents(self, image: bytes) -> bytes:
        require(
            self.kind != 8 and self.offset + self.size <= len(image),
            "bad section range",
        )
        return image[self.offset : self.offset + self.size]


def name_at(table: bytes, offset: int) -> bytes:
    end = table.find(b"\0", offset, offset + 1025)
    require(0 <= offset <= end, "invalid or unbounded ELF name")
    return table[offset:end]


def check_symbols(image: bytes, sections: list[Section]) -> None:
    text, symbols, names = sections[1], sections[6], sections[7].contents(image)
    require(
        symbols.link == 7 and symbols.stride == SYMBOL.size,
        "invalid symbol table linkage",
    )
    count, tail = divmod(symbols.size, SYMBOL.size)
    require(
        not tail and 3 <= count <= 4096 and symbols.info == count - 2,
        "invalid symbol count",
    )
    data = symbols.contents(image)
    require(data[: SYMBOL.size] == bytes(SYMBOL.size), "invalid null symbol")
    require(names[:1] == names[-1:] == b"\0", "invalid symbol strings")
    functions = {}
    for i in range(1, count):
        name, info, other, index, address, size = SYMBOL.unpack_from(
            data, i * SYMBOL.size
        )
        key = name_at(names, name)
        require(
            other == 0 and info >> 4 == int(i >= symbols.info), "bad symbol binding"
        )
        if info == 4:  # STT_FILE
            require(index == 0xFFF1 and not address and not size, "bad source identity")
            continue
        require(
            1 <= index <= 5 and info in (1, 2, 3, 0x12),
            "undefined or unsupported symbol",
        )
        owned = sections[index]
        require(
            owned.addr <= address and address + size <= owned.addr + owned.size,
            "bad symbol range",
        )
        if info == 0x12:
            require(
                index == 1 and size > 0 and key not in functions,
                "invalid entry function",
            )
            functions[key] = (address, size)
    require(
        set(functions) == {ENTRY.encode(), PAYLOAD.encode()}, "unexpected image ABI"
    )
    start, length = functions[ENTRY.encode()]
    require(
        start == text.addr and start + length <= functions[PAYLOAD.encode()][0],
        "image entry overlaps payload",
    )


def inspect_kernel(image: bytes) -> None:
    """Reject any layout outside the fixed script, including extra program headers."""
    require(HEADER.size <= len(image) <= 2 * MIB, "ELF file size out of bounds")
    ident, kind, machine, version, entry, ph, sh, flags, eh, pe, pn, se, sn, strings = (
        HEADER.unpack_from(image)
    )
    require(
        (ident, kind, machine, version, entry, flags) == (IDENT, 2, 62, 1, BASE, 0),
        "invalid ELF identity",
    )
    require(
        (eh, ph, pe, pn) == (HEADER.size, HEADER.size, SEGMENT.size, 3),
        "bad program header table",
    )
    require(
        (se, sn, strings) == (SECTION.size, 9, 8)
        and sh % 8 == 0
        and sh + sn * se == len(image)
        and sh >= ph + pe * pn,
        "bad section header table",
    )
    sections = [Section(*SECTION.unpack_from(image, sh + i * se)) for i in range(sn)]
    require(image[sh : sh + se] == bytes(se), "bad null section")
    labels = sections[strings].contents(image)
    require(labels[:1] == labels[-1:] == b"\0", "invalid section strings")
    allowed = [
        (b".text", 1, {6}),
        (b".rodata", 1, {2, 0x12, 0x32}),
        (b".boot_tables", 1, {2}),
        (b".limine_requests", 1, {3}),
        (b".bss", 8, {3}),
        (b".symtab", 2, {0}),
        (b".strtab", 3, {0}),
        (b".shstrtab", 3, {0}),
    ]
    cursor = ph + pn * pe
    for i, (label, stype, permitted) in enumerate(allowed, 1):
        s = sections[i]
        require(
            name_at(labels, s.name) == label
            and s.kind == stype
            and s.flags in permitted,
            "unexpected section type, name or permissions",
        )
        require(
            s.size > 0
            and s.alignment in {1, 2, 4, 8, 16, 32, 64, PAGE}
            and s.addr % s.alignment == s.offset % s.alignment == 0,
            "invalid alignment",
        )
        require(
            cursor <= s.offset <= sh and not any(image[cursor : s.offset]),
            "overlap or hidden data",
        )
        if i != 6:
            require(not s.link and not s.info, "unexpected section metadata")
            require(s.stride == (1 if s.flags & 0x10 else 0), "invalid entry size")
        if i >= 6:
            require(not s.addr, "nonallocated section has a runtime address")
        if i != 5:
            cursor = s.offset + s.size
    require(cursor <= sh and not any(image[cursor:sh]), "trailing section data")
    text, rodata, tables, requests, zero = sections[1:6]
    require(
        requests.contents(image) == protocol_words(), "invalid Limine request block"
    )
    require(
        zero.size == 8864
        and zero.alignment == 16
        and zero.addr == requests.addr + requests.size
        and zero.offset == requests.offset + requests.size,
        "invalid zero-fill range",
    )
    table_offset = (rodata.size + 7) & ~7
    require(
        tables.alignment == 8
        and tables.offset == rodata.offset + table_offset
        and tables.addr == rodata.addr + table_offset
        and tables.contents(image)
        == struct.pack("<HQHQ", 39, zero.addr + 8, 511, zero.addr + 160),
        "invalid descriptor tables",
    )
    # Exact R-X, R-- and RW- segments. Require whole page separation in
    # both virtual and file space, no writable alias or unowned mapping.
    mappings = (
        (text, 5, text.size, 0),
        (rodata, 4, table_offset + tables.size, 0),
        (requests, 6, requests.size, zero.size),
    )
    for i, (s, perm, size, extra) in enumerate(mappings):
        require(
            s.addr == BASE + i * PAGE and s.offset == (i + 1) * PAGE and size <= PAGE,
            "noncanonical high-half layout",
        )
        expected = (1, perm, s.offset, s.addr, s.addr, size, size + extra, PAGE)
        require(
            SEGMENT.unpack_from(image, ph + i * pe) == expected, "invalid load mapping"
        )
    check_symbols(image, sections)
