"""Test the public command and the Core 1 binary envelope on every compiler host."""

import os
from pathlib import Path
import subprocess

root = Path("work/wasm")
root.mkdir(parents=True)
src = root / "source.nb"
output = root / "out/answer.wasm"
example = Path(os.environ["NEBULA_REPO_ROOT"]) / "examples/wasm_pricing/pricing.nb"
env = dict(os.environ, CXX=str(root.resolve() / "no-cxx"), CC=str(root.resolve() / "no-cc"))


def build(source, target, *options, code=0, error=""):
    result = subprocess.run(
        [env["NEBULA_BINARY"], "build", source, "--emit", "wasm", "-o", target, *options],
        capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=15,
    )
    assert result.returncode == code and error in result.stderr, result


def check_only_output():
    # MSYS2 may mix separators when reconstructing Path objects in iterdir().
    # Compare the complete directory listing, including case, in its own namespace.
    entries = os.listdir(output.parent)
    assert entries == [output.name], f"unexpected WebAssembly output entries: {entries!r}"
    assert output.is_file() and not output.is_symlink(), output


# Single () -> i64 type, function 0, export "answer", no locals, i64.const 42,
# return, unreachable guard at the syntactic join, end.
expected = bytes.fromhex(
    "0061736d01000000 0105016000017e 03020100 070a0106616e737765720000 0a08010600422a0f000b"
)
src.write_text("@export @abi_c fn answer() -> Int { return 42 }\n", encoding="utf-8")
build(src, output)
assert output.read_bytes() == expected
check_only_output()
build(example, output, "--mode", "release", "--warnings-as-errors")
first = output.read_bytes()
assert first.startswith(b"\x00asm\x01\x00\x00\x00") and b"amount_due" in first
build(example, output, "--target", "wasm32-unknown-unknown", "--panic", "trap")
assert output.read_bytes() == first
check_only_output()
for options in (["--emit-cpp"], ["--panic", "abort"], ["--target", "host"], ["--profile", "hosted"]):
    build(src, output, *options, code=2, error="--emit wasm requires")
    assert output.read_bytes() == first

# Test the public compiler on hosts without a Wasm engine as well.
for module in ("tests/wasm/match.nb", "examples/wasm_shipping/shipping.nb"):
    path = Path(os.environ["NEBULA_REPO_ROOT"]) / module
    build(path, output, "--warnings-as-errors")
    generated = output.read_bytes()
    assert generated.startswith(b"\x00asm\x01\x00\x00\x00")
    build(path, output, "--mode", "release")
    assert output.read_bytes() == generated
    check_only_output()
    first = generated

src.write_text("enum Tag { Done(Void) }\n@export @abi_c fn bad() -> Tag { return Done() }\n",
               encoding="utf-8")
build(src, output, code=1, error="NBL-T131")
assert output.read_bytes() == first

for bad in (
    "enum State { Off(Void) Active(Int) }\n"
    "fn code(s: State) -> Int { return match s { Off => 0, Active(n) => n } }\n"
    "@export @abi_c fn bad() -> Int { return code(Off()) }",
    "fn hidden() -> Int { return 1 }",
    "extern fn host(n: Int) -> Int\n@export @abi_c fn bad() -> Int { return host(1) }",
    "fn change(ref n: Int) { n = 2 }\n@export @abi_c fn bad() -> Int { let x = 1 change(x) return x }",
    '@export @abi_c fn bad() -> Int { print("no host") return 0 }',
):
    src.write_text(bad + "\n", encoding="utf-8")
    build(src, output, code=1, error="NBL-BE-WASM")
    assert output.read_bytes() == first

before = src.read_bytes()
build(example, src, code=1, error="NBL-CLI-WASM-OUTPUT")
assert src.read_bytes() == before
output.write_bytes(b"unrelated payload")
build(example, output, code=1, error="NBL-CLI-WASM-OUTPUT")
assert output.read_bytes() == b"unrelated payload"
check_only_output()
if os.name == "posix":
    link = output.parent / "indirect.wasm"
    link.symlink_to(output.name)
    build(example, link, code=1, error="NBL-CLI-WASM-OUTPUT")
    assert link.is_symlink() and output.read_bytes() == b"unrelated payload"
print("direct-wasm-ok")
