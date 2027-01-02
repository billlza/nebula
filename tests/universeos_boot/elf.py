"""Exact, bounded ELF policy for the x86-64 Limine process experiment."""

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
        "<34Q",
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
        *words("request_common_magic", 2),
        0x71BA76863CC55F63,
        0xB2644A48C516A487,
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


def check_symbols(image: bytes, sections: list[Section]) -> dict[str, int]:
    text, symbols, names = sections[1], sections[7], sections[8].contents(image)
    require(
        symbols.link == 8 and symbols.stride == SYMBOL.size,
        "invalid symbol table linkage",
    )
    count, tail = divmod(symbols.size, SYMBOL.size)
    require(
        not tail and 5 <= count <= 4096 and symbols.info == count - 4,
        "invalid symbol count",
    )
    data = symbols.contents(image)
    require(data[: SYMBOL.size] == bytes(SYMBOL.size), "invalid null symbol")
    require(names[:1] == names[-1:] == b"\0", "invalid symbol strings")
    functions = {}
    local = {}
    boundaries = {
        b"uos_readonly": (2, sections[2].addr),
        b"uos_readwrite": (5, sections[5].addr),
        b"uos_image_limit": (6, sections[6].addr + sections[6].size),
    }
    objects = {
        b"cpu": (sections[6].addr, 12464),
        b"machine": (sections[6].addr + 12464, 7736),
        b"uos_supervisor_sp": (sections[6].addr + 20200, 8),
    }
    for i in range(1, count):
        name, info, other, index, address, size = SYMBOL.unpack_from(
            data, i * SYMBOL.size
        )
        key = name_at(names, name)
        if info == 0:
            require(
                i < symbols.info
                and other == 2
                and not size
                and boundaries.pop(key, None) == (index, address),
                "invalid kernel boundary",
            )
            continue
        require(
            other == 0 and info >> 4 == int(i >= symbols.info), "bad symbol binding"
        )
        if info == 4:  # STT_FILE
            require(index == 0xFFF1 and not address and not size, "bad source identity")
            continue
        require(
            1 <= index <= 6 and info in (1, 2, 3, 0x12),
            "undefined or unsupported symbol",
        )
        owned = sections[index]
        require(
            owned.addr <= address and address + size <= owned.addr + owned.size,
            "bad symbol range",
        )
        if index == 6:
            require(
                info == 1 and objects.pop(key, None) == (address, size),
                "invalid CPU or process storage",
            )
        if info == 2:
            require(index == 1 and size and key not in local, "invalid local function")
            local[key] = address
        if info == 0x12:
            require(
                index == 1 and size > 0 and key not in functions,
                "invalid entry function",
            )
            functions[key] = (address, size)
    require(
        set(functions)
        == {
            ENTRY.encode(),
            PAYLOAD.encode(),
            b"nebula_uos_v1_i_iii_next_ready",
            b"nebula_uos_v1_b_iiiiib_report",
        },
        "unexpected image ABI",
    )
    require(
        not boundaries and not objects, "missing kernel boundary or process storage"
    )
    require(functions[ENTRY.encode()][0] == text.addr, "bad start address")
    end = text.addr
    for address, size in sorted(functions.values()):
        require(address >= end, "overlapping kernel exports")
        end = address + size
    names = (
        "uos_kernel",
        "uos_spawn_batch",
        "uos_enter",
        "uos_capture",
        "timer_tick",
        "service_gate",
        "page_fault",
        "general_protection",
        "invalid_opcode",
        "double_fault",
    )
    require(all(n.encode() in local for n in names), "missing context transition")
    return {
        **{k.decode(): v[0] for k, v in functions.items()},
        **{n: local[n.encode()] for n in names},
    }


def align_page(value: int) -> int:
    return (value + PAGE - 1) & -PAGE


def inspect_kernel(image: bytes, task: bytes | None = None) -> dict[str, int]:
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
        (se, sn, strings) == (SECTION.size, 10, 9)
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
        (b".task_image", 1, {2}),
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
        if i != 7:
            require(not s.link and not s.info, "unexpected section metadata")
            # lld merges the string literal and fixed switch tables. The
            # resulting heterogeneous read-only section has no fixed stride.
            require(s.stride == 0, "invalid entry size")
        if i >= 7:
            require(not s.addr, "nonallocated section has a runtime address")
        if i != 6:
            cursor = s.offset + s.size
    require(cursor <= sh and not any(image[cursor:sh]), "trailing section data")
    text, rodata, tables, user, requests, zero = sections[1:7]
    require(
        requests.contents(image) == protocol_words(), "invalid Limine request block"
    )
    require(
        zero.size == 20208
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
        == struct.pack("<HQHQ", 55, zero.addr + 8, 4095, zero.addr + 176),
        "invalid descriptor tables",
    )
    require(
        user.size == PAGE
        and user.alignment == PAGE
        and user.offset == rodata.offset + PAGE
        and user.addr == rodata.addr + PAGE,
        "bad task layout",
    )
    page = user.contents(image)
    require(
        page[0] == 0xE9 and 0 <= struct.unpack_from("<i", page, 1)[0] < PAGE - 5,
        "bad task jump",
    )
    if task is not None:
        require(
            5 < len(task) <= PAGE
            and struct.unpack_from("<i", page, 1)[0] + 5 < len(task)
            and task.ljust(PAGE, b"\xcc") == page,
            "unbound user image",
        )
    # Demand three page-separated R-X, R-- and RW- segments. Limit the
    # complete loaded image below the supervisor stack's lower guard.
    offset = 0
    mappings = (
        (text, 5, text.size, 0),
        (rodata, 4, 2 * PAGE, 0),
        (requests, 6, requests.size, zero.size),
    )
    for i, (s, perm, size, extra) in enumerate(mappings):
        require(
            s.addr == BASE + offset and s.offset == PAGE + offset,
            "noncanonical high-half layout",
        )
        expected = (1, perm, s.offset, s.addr, s.addr, size, size + extra, PAGE)
        require(
            SEGMENT.unpack_from(image, ph + i * pe) == expected, "invalid load mapping"
        )
        offset += align_page(size + extra)
    require(offset <= 47 * PAGE, "kernel overlaps stack guard")
    return check_symbols(image, sections)
