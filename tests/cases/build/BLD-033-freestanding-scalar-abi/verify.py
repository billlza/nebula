"""Exercise source checks on every host, and the actual C boundary on x86-64 Linux."""

import os
import platform
import subprocess
import sys
from pathlib import Path

repo = Path(os.environ["NEBULA_REPO_ROOT"])
sys.path.insert(0, str(repo / "tests/lib"))
from workspace_command import nebula

root = Path("work/export-abi").resolve()
root.mkdir(parents=True)
target = ("--target", "x86_64-unknown-none", "--panic", "trap")
binary = os.environ["NEBULA_BINARY"]
entry = "@entry\nfn boot() -> Void {\n  unsafe { x86_halt() }\n}\n"


def test(name, source, *args, diagnostic=None, command="check"):
    path = root / (name + ".nb")
    path.write_text(source, encoding="utf-8")
    flags = ["--diag-format", "json", "--warnings-as-errors"]
    if command == "build":
        flags.extend(
            [
                "--emit",
                "freestanding-object",
                "--freestanding-toolchain-root",
                os.environ["NEBULA_FREESTANDING_TOOLCHAIN_ROOT"],
                "--out-dir",
                str(root / name),
            ]
        )
    r = nebula(binary, command, path, *args, *flags)
    log = r.stdout + r.stderr
    if diagnostic is None:
        assert r.returncode == 0 and "warning:" not in log.lower(), log
    else:
        assert r.returncode == 1 and f'"code":"{diagnostic}"' in log, log
        assert not (root / name / (name + ".o")).exists()


def body(stmt):
    return (
        "@entry\nfn boot() -> Void {\nlet word = 0\n" + stmt + "\nif word == 1 {}\n}\n"
    )


def check_c_caller(source, obj):
    executable = root / source.stem
    for cmd in (
        [
            "cc",
            "-std=c11",
            "-Werror",
            "-Wall",
            "-Wextra",
            "-Wpedantic",
            "-no-pie",
            source,
            obj,
            "-o",
            executable,
        ],
        [executable],
    ):
        run = subprocess.run(cmd, capture_output=True, check=True, timeout=30)
        assert not run.stderr and not run.stdout, run


ops = body(
    "unsafe {\nword = uos_syscall(0, 0)\nx86_store64(4096, word)\nword = x86_load64(4096)\n}"
)
test("valid", ops, *target)
test("host", ops, diagnostic="NBL-T052")
test("abort", ops, *target[:2], "--panic", "abort", diagnostic="NBL-T052")
test(
    "incomplete",
    "@export\nfn value() -> Int {return 7}\n" + entry,
    *target,
    diagnostic="NBL-T129",
)
for name, stmt, code in (
    ("read", "word = x86_load64(4096)", "NBL-U001"),
    ("write", "x86_store64(4096, 0)", "NBL-U001"),
    ("direct", "word = uos_syscall(1, 0)", "NBL-U001"),
    ("alias", "let f = uos_syscall\nword = f(1, 0)", "NBL-U001"),
    ("arity", "unsafe { word = uos_syscall(3) }", "NBL-T062"),
    ("bad_read", "unsafe { word = x86_load64(7) }", "NBL-T272"),
    ("bad_write", "unsafe { x86_store64(1, 29) }", "NBL-T272"),
    ("dynamic", "unsafe { word = uos_syscall(word, 1) }", "NBL-T272"),
    ("large", "unsafe { word = uos_syscall(65536, 0) }", "NBL-T272"),
    ("bool", "unsafe { word = uos_syscall(2, true) }", "NBL-T064"),
):
    test(name, body(stmt), *target, diagnostic=code)

if os.name != "nt":
    exports = """@export
@abi_c
fn relay(a: Int, b: Bool, c: Int, d: Int, e: Int, f: Int) -> Int {
  if b { return a + c * 2 + d * 3 + e * 4 + f * 5 }
  return a
}
@export
@abi_c
fn negate(value: Bool) -> Bool { return !value }
@export
@abi_c
fn ping() -> Void {}
"""
    test("scalar", exports + entry, *target, command="build")
    test("ops", ops, *target, command="build")
    obj = root / "scalar/scalar.o"
    data = obj.read_bytes()
    for sym in ("i_ibiiii_relay", "b_b_negate", "v_n_ping"):
        assert data.count(b"nebula_uos_v1_" + sym.encode() + b"\0") == 1
    assert b"\xcd\x80" in (root / "ops/ops.o").read_bytes()
    bounded = "".join(
        f"@export\n@abi_c\nfn export_{i}() -> Int {{return {i}}}\n" for i in range(64)
    )
    test("limit", bounded + entry, *target, command="build")
    capped = (root / "limit/limit.o").read_bytes()
    for i in range(64):
        assert capped.count(f"nebula_uos_v1_i_n_export_{i}\0".encode()) == 1
    test(
        "overflow",
        bounded + "@export\n@abi_c\nfn excess() -> Int {return 64}\n" + entry,
        *target,
        diagnostic="NBL-BE-FS-ABI",
        command="build",
    )
    for name, text, code in (
        (
            "seven",
            "@export\n@abi_c\nfn seven(a:Int,b:Int,c:Int,d:Int,e:Int,f:Int,g:Int)->Int {return a+b+c+d+e+f+g}\n"
            + entry,
            "NBL-BE-FS-ABI",
        ),
        (
            "floating",
            "@export\n@abi_c\nfn half(x:Float)->Float {return x}\n" + entry,
            "NBL-BE-FS-ABI",
        ),
        ("entry_export", "@export\n@abi_c\n" + entry, "NBL-BE-FS-ABI"),
        (
            "nested",
            body("unsafe { x86_store64(x86_load64(8), word) }"),
            "NBL-BE-FS-FEATURE",
        ),
        (
            "indirect",
            body("unsafe { let f = uos_syscall\nword = f(1, 0) }"),
            "NBL-BE-FS-FEATURE",
        ),
    ):
        test(name, text, *target, diagnostic=code, command="build")
    kernel = repo / "boot/uos-x86_64-limine-v1/smoke/kernel.nb"
    test("kernel", kernel.read_text(encoding="utf-8"), *target, command="build")
    guest = root / "kernel/kernel.o"
    assert guest.read_bytes().count(b"nebula_uos_v1_i_iii_next_ready\0") == 1
    if sys.platform == "linux" and platform.machine() == "x86_64":
        caller = root / "caller.c"
        caller.write_text(
            """#include <stdint.h>
extern int64_t nebula_uos_v1_i_ibiiii_relay(int64_t,_Bool,int64_t,int64_t,int64_t,int64_t);
extern _Bool nebula_uos_v1_b_b_negate(_Bool);
extern void nebula_uos_v1_v_n_ping(void);
int main(void) {
  nebula_uos_v1_v_n_ping();
  if (nebula_uos_v1_i_ibiiii_relay(-17,1,1,2,3,4) != 23) return 1;
  if (nebula_uos_v1_i_ibiiii_relay(INT64_MIN,0,0,0,0,0) != INT64_MIN) return 2;
  return !nebula_uos_v1_b_b_negate(0) || nebula_uos_v1_b_b_negate(1);
}
""",
            encoding="ascii",
        )
        check_c_caller(caller, obj)
        check_c_caller(Path(__file__).with_name("round_robin.c"), guest)
print("freestanding-scalar-abi-ok")
