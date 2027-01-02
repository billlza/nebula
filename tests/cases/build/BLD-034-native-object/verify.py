"""Check the object boundary on every host and execute unprivileged exports on Linux."""

import os
import platform
import signal
import struct
import subprocess
import sys
from pathlib import Path

repo = Path(os.environ["NEBULA_REPO_ROOT"])
sys.path.insert(0, str(repo / "tests/lib"))
from workspace_command import nebula

case = Path(__file__).resolve().parent
smoke = repo / "boot/uos-x86_64-limine-v1/smoke"
work = Path("work/native").resolve()
work.mkdir(parents=True)
target = ("--target", "x86_64-unknown-none", "--panic", "trap")
env = dict(os.environ, CC=str(work / "no-cc"), CXX=str(work / "no-cxx"))
if os.name == "posix":
    env["PATH"] = str(work / "no-tools")


def build(src, out, flags=target, code=0, error=""):
    result = nebula(
        os.environ["NEBULA_BINARY"], "build", src, "--emit", "native-object",
        *flags, "--mode", "release", "--warnings-as-errors", *out,
        env=env, timeout_sec=30,
    )
    assert result.returncode == code and error in result.stderr, result


def audit(data, exports, literals):
    # Independently resolve the section graph, symbols and RIP-relative fixups.
    header = struct.unpack_from("<16sHHIQQQIHHHHHH", data)
    assert header[0][:7] == b"\x7fELF\x02\x01\x01"
    assert header[1:6] == (1, 62, 1, 0, 0) and header[10:12] == (0, 64)
    sections = [
        struct.unpack_from("<IIQQQQIIQQ", data, header[6] + 64 * i)
        for i in range(header[12])
    ]

    def section(index):
        offset, length = sections[index][4:6]
        assert offset + length <= len(data)
        return data[offset:offset + length]

    def name(table, index):
        return table[index:table.index(0, index)].decode("ascii")

    names = section(header[13])
    ids = {name(names, s[0]): i for i, s in enumerate(sections)}
    assert len(ids) == len(sections) == 8
    assert set(ids) == {"", ".text", ".rodata", ".rela.text", ".symtab",
                        ".strtab", ".shstrtab", ".note.GNU-stack"}
    text, ro, sym, rel = (ids[k] for k in (".text", ".rodata", ".symtab", ".rela.text"))
    assert sections[text][1:3] == (1, 6) and sections[ro][1:3] == (1, 2)
    assert not any(s[2] & 1 for s in sections)
    assert sections[ids[".note.GNU-stack"]][2] == 0
    assert sections[sym][6:] == (ids[".strtab"], 2, 8, 24)
    symbols = list(struct.iter_unpack("<IBBHQQ", section(sym)))
    assert symbols[:2] == [(0, 0, 0, 0, 0, 0), (0, 3, 0, ro, 0, 0)]
    found = []
    for n, info, other, sh, start, size in symbols[2:]:
        assert (info, other, sh) == (0x12, 0, text)
        assert size and start + size <= len(section(text))
        found.append(name(section(ids[".strtab"]), n))
    expected = ["__nebula_uos_payload_entry_v1", *("nebula_uos_v1_" + x for x in exports)]
    assert sorted(found) == sorted(expected), found
    assert sections[rel][6:] == (sym, text, 8, 24)
    fixups = list(struct.iter_unpack("<QQq", section(rel)))
    assert bool(fixups) == literals
    for offset, kind, addend in fixups:
        assert kind == (1 << 32) | 2 and offset + 4 <= len(section(text))
        assert 0 <= addend + 4 < len(section(ro))


def check(src, exports=(), literals=False):
    directory = work / src.stem
    out = directory / (src.stem + ".native.o")
    build(src, ["--out-dir", directory])
    data = out.read_bytes()
    audit(data, exports, literals)
    build(src, ["-o", out])
    assert os.listdir(directory) == [out.name] and out.read_bytes() == data
    other = work / (src.stem + ".o")
    build(src, ["-o", other])
    assert other.read_bytes() == data
    return out


kernel = check(smoke / "kernel.nb", ["i_iii_next_ready", "b_iiiiib_report"], True)
task = check(smoke / "task.nb")
scalar = check(case / "scalar.nb", [
    "i_ibiiii_relay", "i_ii_divide", "i_ii_remain", "b_ii_guarded",
    "i_i_byte", "i_i_loop_sum", "i_ii_exchange",
], True)

bad = work / "bad.o"
source = work / "bad.nb"
for flags, diagnostic in (
    (target[:2], "requires explicit --panic trap"),
    (target[2:], "requires explicit --target"),
    (("--target", "host", *target[2:]), "supports only --target"),
    ((*target[:2], "--panic", "abort"), "supports only --panic trap"),
    ((*target, "--emit-cpp"), "does not produce C++"),
    ((*target, "--freestanding-toolchain-root", work), "requires --emit freestanding-object"),
):
    build(smoke / "kernel.nb", ["-o", bad], flags, 2, diagnostic)
    assert not bad.exists()

for text, error in (
    ("@entry fn boot() -> Void { boot() }", "NBL-BE-X86"),
    ("extern fn external() -> Void\n@entry fn boot() -> Void { external() }", "NBL-BE-FS-CALL"),
    ("@entry fn boot() -> Void { x86_halt() }", "NBL-U001"),
    ("@entry fn boot() -> Void { unsafe { x86_store64(x86_load64(8), 1) } }", "NBL-BE-FS-FEATURE"),
    ("fn change(ref n: Int) { n = 2 }\n@entry fn boot() -> Void { let x = 1 change(x) }",
     "NBL-BE-FS-CALL"),
    ("@export @abi_c fn invalid(v: Float) -> Float { return v }\n@entry fn boot() -> Void {}",
     "NBL-BE-FS-ABI"),
    ("@entry fn boot() -> Void { f0() }\n" + "".join(
        f"fn f{i}() -> Void {{ f{i+1}() }}\n" for i in range(256)
    ) + "fn f256() -> Void {}", "NBL-BE-X86"),
):
    source.write_text(text + "\n", encoding="utf-8")
    build(source, ["-o", bad], code=1, error=error)
    assert not bad.exists()

for path in (kernel, source, bad):
    if path == bad:
        bad.write_bytes(b"unrelated")
    saved = path.read_bytes()
    build(smoke / "task.nb", ["-o", path], code=1, error="NBL-CLI-X86-OUTPUT")
    assert path.read_bytes() == saved
if os.name == "posix":
    link = work / "indirect.o"
    link.symlink_to(bad.name)
    build(smoke / "task.nb", ["-o", link], code=1, error="NBL-CLI-X86-OUTPUT")
    assert link.is_symlink() and bad.read_bytes() == b"unrelated"


def execute(caller, obj):
    executable = work / "bin" / caller.stem
    executable.parent.mkdir(exist_ok=True)
    subprocess.run(
        ["cc", "-std=c11", "-Werror", "-Wall", "-Wextra", "-Wpedantic", "-O2",
         caller, obj, "-o", executable],
        check=True, timeout=30,
    )
    subprocess.run([executable], check=True, timeout=5)
    return executable


if sys.platform == "linux" and platform.machine() == "x86_64":
    execute(case.parent / "BLD-033-freestanding-scalar-abi/round_robin.c", kernel)
    program = execute(case / "scalar.c", scalar)
    for probe in "amdrzbeu":
        result = subprocess.run([program, probe], timeout=5)
        assert result.returncode == -signal.SIGILL, (probe, result)
print("native-object-ok")
