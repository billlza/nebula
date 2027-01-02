"""Cross-host diagnostics and real target emission, including the serial smoke."""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

repo = Path(os.environ["NEBULA_REPO_ROOT"])
sys.path.insert(0, str(repo / "tests" / "lib"))
sys.path.insert(0, str(repo / "tests"))
from universeos_boot.elf import IDENT, inspect_kernel
from universeos_boot.link import ADAPTER_ARGS, sources
from universeos_boot.verified import Rejected, execute
from workspace_command import nebula

binary = os.environ["NEBULA_BINARY"]
source = repo / "boot/uos-x86_64-limine-v1/smoke/kernel.nb"
task = source.with_name("task.nb")
target = ("--target", "x86_64-unknown-none", "--panic", "trap")
work = Path("work/byte-io")
work.mkdir(parents=True)
output = work / "output"


def invoke(command, file, args, diagnostic=None):
    result = nebula(
        binary, command, file, *args, "--diag-format", "json", "--warnings-as-errors"
    )
    log = result.stdout + result.stderr
    if diagnostic is None:
        assert result.returncode == 0 and "warning:" not in log.lower(), log
    else:
        assert result.returncode == 1, log
        assert f'"code":"{diagnostic}"' in log, log
        assert not output.exists() or not any(output.rglob("*.o")), log


def fixture(label, body, prefix=""):
    path = work / (label + ".nb")
    path.write_text(
        prefix + "@entry\nfn boot() -> Void {\n" + body + "\n}\n", encoding="utf-8"
    )
    return path


invoke("check", source, target)
invoke("check", task, target)
invoke("check", task, (), "NBL-T052")
invoke("check", source, (), "NBL-T052")
invoke("check", source, ("--no-std",), "NBL-T052")
invoke("check", source, ("--target", target[1], "--panic", "abort"), "NBL-T052")
invoke("check", source, ("--target", "system", "--panic", "trap"), "NBL-T052")
invoke(
    "check", source, ("--target", "aarch64-unknown-none", "--panic", "trap"), "NBL-T052"
)
invoke("check", fixture("safe", "x86_out8(1016, 65)"), target, "NBL-U001")
invoke("check", fixture("unsafe_halt", "x86_halt()"), target, "NBL-U001")
invoke("check", fixture("host_halt", "unsafe { x86_halt() }"), (), "NBL-T052")
invoke("check", fixture("halt", "unsafe { x86_halt() }"), target)
invoke("check", fixture("halt_args", "unsafe { x86_halt(0) }"), target, "NBL-T062")
invoke("check", fixture("halt_alias", "let f = x86_halt\nf()"), target, "NBL-U001")
invoke(
    "check",
    fixture("read_alias", "let f = x86_in8\nif f(25) == 0 {}"),
    target,
    "NBL-U001",
)
ordinary = fixture(
    "ordinary", "if x86_halt() == 5 {}", "fn x86_halt() -> Int { return 5 }\n"
)
invoke("check", ordinary, ())
invoke("check", ordinary, target, "NBL-T003")
invoke("check", ordinary, ())
invoke(
    "check",
    fixture("limit", 'if literal_byte_at("' + "π" * 2048 + '", 4096) == 0 {}'),
    target,
)
invoke(
    "check",
    fixture("safe_in", "let n = x86_in8(1021)\nif n == 0 {}"),
    target,
    "NBL-U001",
)
invoke(
    "check",
    fixture("shadow", "", "extern fn x86_in8(port: Int) -> Int\n"),
    target,
    "NBL-T003",
)
invoke(
    "check",
    fixture("shadow_fn", "", "fn x86_out8(a: Int, b: Int) -> Void {}\n"),
    target,
    "NBL-T003",
)
for label, body in (
    ("port", "unsafe { x86_out8(65536, 1) }"),
    ("dynamic", "let p = 100\nunsafe { x86_out8(p, 1) }"),
    ("bad_input", "let n = 0\nunsafe { n = x86_in8(65536) }\nif n == 1 {}"),
    ("wide", "unsafe { x86_out8(0, 256) }"),
    ("dynamic_text", 'let s = "a"\nif literal_byte_at(s, 0) == 0 {}'),
    ("long", 'if literal_byte_at("' + "a" * 4097 + '", 0) == 0 {}'),
    ("wide_text", 'if literal_byte_at("' + "π" * 2049 + '", 0) == 0 {}'),
    ("index", 'if literal_byte_at("a", 2) == 0 {}'),
):
    invoke("check", fixture(label, body), target, "NBL-T272")

if os.name != "nt":
    tools = os.environ["NEBULA_FREESTANDING_TOOLCHAIN_ROOT"]
    # Compile the real ABI adapter against the same cross-target fixture.
    # This checks compatibility separately from the pinned opt-in link.
    adapter = (work / "adapter").resolve()
    (adapter / "include").mkdir(parents=True)
    for name, data in sources().items():
        (adapter / name).write_bytes(data)
    execute(adapter, [str(Path(tools) / "bin/clang++"), *ADAPTER_ARGS], 30)
    stub = (adapter / "limine_adapter.o").read_bytes()
    assert stub.startswith(IDENT + b"\x01\x00\x3e\x00")
    assert (
        b"__nebula_uos_payload_entry_v1" in stub
        and b"nebula_uos_v1_i_iii_next_ready" in stub
        and b"nebula_uos_v1_b_iiiiib_report" in stub
        and b"nebula-uos-boot-hello" not in stub
    )
    try:
        inspect_kernel(stub)
    except Rejected as error:
        assert str(error) == "invalid ELF identity"
    else:
        raise AssertionError("accepted a relocatable object as a kernel")
    build = (
        *target,
        "--emit",
        "freestanding-object",
        "--freestanding-toolchain-root",
        tools,
    )
    # Ordinary system-profile builds are still hosted. Never send a target
    # instruction to that backend, even after a successful target check.
    invoke("build", source, (*target, "--out-dir", output), "NBL-T052")
    for label, body in (
        ("unrelated", "unsafe { x86_out8(0, 1)\nlet a = 2\nif a == 1 {} }"),
        ("nested", "unsafe { x86_out8(1016, x86_in8(1021)) }"),
        ("indirect", "unsafe { let f = x86_out8\nf(0, 0) }"),
    ):
        invoke(
            "build",
            fixture(label, body),
            (*build, "--out-dir", output),
            "NBL-BE-FS-FEATURE",
        )

    edge = fixture(
        "edge",
        "let n = 0\nunsafe { n = x86_in8(65535)\nx86_out8(0, 255)\nx86_out8(0, n) }\n"
        'if literal_byte_at("", 0) == (0 - 1) && literal_byte_at("π", 2) == (0 - 1) {}',
    )
    for path, mode in [
        (edge, "debug"),
        (source, "debug"),
        (source, "release"),
        (task, "release"),
    ]:
        dest = work / (path.stem + "-" + mode)
        invoke("build", path, (*build, "--mode", mode, "--out-dir", dest))
        obj = (dest / (path.stem + ".o")).read_bytes()
        cpp = (dest / (path.stem + ".freestanding.cpp")).read_text()
        assert obj[:7] == b"\x7fELF\x02\x01\x01" and obj[16:20] == b"\x01\x00>\x00"
        assert "__nebula_uos_payload_entry_v1" in cpp
        assert "inb %w1, %b0" in cpp and "__builtin_trap()" in cpp
        if path == task:
            assert "int $0x80" in cpp and b"\xcd\x80" in obj
            assert "movq (%1), %0" in cpp and "movq %1, (%0)" in cpp
            assert cpp.count("const auto __nebula_operand_0 = ") >= 3
            assert "outb %b0, %w1" not in cpp and b"nebula_uos_v1_" not in obj
        else:
            assert "outb %b0, %w1" in cpp and "b < 0 || b > 255" in cpp
        assert not any(
            word in cpp for word in ("#include", "std::", "nebula::rt", "throw ")
        )
        meta = dict(
            row.split("=", 1)
            for row in (dest / (path.stem + ".o.nebmeta")).read_text().splitlines()
        )
        assert meta["artifact_sha256"] == hashlib.sha256(obj).hexdigest()
        if path == edge:
            assert "207, 128, 0" in cpp and "i == 0 ? -1" in cpp
        elif path == source:
            assert b"nebula_uos_v1_i_iii_next_ready" in obj
            assert b"nebula_uos_v1_b_iiiiib_report" in obj
            assert b"nebula-uos-boot-hello\n" in obj
            assert '__volatile__("cli"' in cpp and '__volatile__("hlt"' in cpp
print("freestanding-byte-io-ok")
