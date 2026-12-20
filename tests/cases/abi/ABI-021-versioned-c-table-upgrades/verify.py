import os
from pathlib import Path
import shutil
import subprocess
import sys


def build(label: str, module: str, exports: list[str]) -> Path:
    root = Path("work") / label
    root.mkdir()
    source = root / "mathops.nb"
    contents = f"module {module}\n" + "".join(f"@export @abi_c\n{fn}\n" for fn in exports)
    source.write_text(contents, encoding="utf-8")
    out = root / "lib"
    subprocess.run(
        [os.environ["NEBULA_BINARY"], "build", source, "--emit", "sharedlib", "--out-dir", out],
        check=True, timeout=120,
    )
    return out


def compile_host(original: Path) -> Path:
    case = Path(__file__).parent
    obj = Path("work/host.o")
    host = Path("work/host.exe" if os.name == "nt" else "work/host")
    subprocess.run(
        [os.environ.get("CC", "clang"), "-std=c11", "-Wstrict-prototypes", "-Werror",
         "-Wall", "-Wextra", "-pedantic", "-I", original, "-c", case / "host.c", "-o", obj],
        check=True, timeout=60,
    )
    if os.name == "nt":
        link = [original / "libmathops.dll.a"]
    else:
        origin = "@executable_path" if sys.platform == "darwin" else "$ORIGIN"
        link = ["-L", original, "-lmathops", f"-Wl,-rpath,{origin}"]
    subprocess.run(
        [os.environ.get("CXX", "clang++"), obj, *link, "-o", host],
        check=True, timeout=60,
    )
    return host


def verify(host: Path, directory: Path, version: int, expected: str) -> None:
    # The executable finds the adjacent shared library on every platform.
    # Never relink or recompile against a replacement header.
    image = shutil.copy2(host, directory / host.name)
    result = subprocess.run(
        [image, str(version)], capture_output=True, text=True, timeout=20, check=True,
    )
    if result.stdout != expected + "\n" or result.stderr:
        raise AssertionError(f"unexpected binding for {directory}: {result!r}")
    print(directory.parent.name, expected)


def alpha(version: int) -> str:
    return f"fn alpha() -> Int {{ return {version} }}"


mapping = "fn map(x: Int, add: Bool) -> Int { if add { return x + 1 } return x }"
old = build("original", "foo.bar", [alpha(1), mapping])
binary = compile_host(old)
verify(binary, old, 1, "bound")
new = build("extended", "foo.bar", [
    "fn map(n: Int, inc: Bool) -> Int { if inc { return n + 2 } return n }",
    "fn additional() -> Int { return 100 }",
    alpha(2),
])
verify(binary, new, 2, "bound")
verify(binary, build("removed", "foo.bar", [alpha(3)]), 3, "rejected")
verify(binary, build("result", "foo.bar", [
    alpha(4), "fn map(x: Int, add: Bool) -> Float { return 1.0 }",
]), 4, "rejected")
verify(binary, build("parameter", "foo.bar", [
    alpha(5), "fn map(x: Float, add: Bool) -> Int { return 1 }",
]), 5, "rejected")
# Same public spelling after normalization, different module identity.
verify(binary, build("identity", "foo_bar", [alpha(6), mapping]), 6, "rejected")
