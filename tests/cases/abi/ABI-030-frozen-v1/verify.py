"""Cross the hosted v1 boundary without regenerating both sides of a pair."""

import os
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(os.environ["NEBULA_TESTS_ROOT"]) / "lib"))
from process_containment import (
    INFRASTRUCTURE_ERROR_RETURN_CODE,
    cooperative_posix_spawn_pass_fds,
)

CASE = Path(__file__).parent
V1 = CASE / "v1"
WORK = Path("work")
CC = os.environ.get("CC", "clang")
CXX = os.environ.get("CXX", "clang++")
STRICT = ["-Wall", "-Wextra", "-Werror", "-pedantic"]
IMPORT_LIBRARY = "libkit-Z.dll.a"


def verify_snapshot() -> None:
    # Only the historical inputs are pinned. Allow CRLF checkouts on Windows.
    for name, digest in {
        "kit-Z.nb": "cb554d61307ef74c5c3eae20eacbae71c8b510f634770254bd5160cc468374ab",
        "kit-Z.h": "1e38afaaf834a61f830857169df311471827717d09f11efce78f1315cc6ce1e5",
        "provider.cpp": "adc49781a7966244bceaa47572fb9a444834e53d8a931392341e90ff5e5df2b2",
    }.items():
        actual = sha256((V1 / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if actual != digest:
            raise AssertionError(f"v1 snapshot changed: {name} has SHA-256 {actual}")


def build(*command: str | Path) -> None:
    result = subprocess.run(
        command, timeout=120, check=False, pass_fds=cooperative_posix_spawn_pass_fds()
    )
    if result.returncode == INFRASTRUCTURE_ERROR_RETURN_CODE:
        raise SystemExit(result.returncode)
    result.check_returncode()


def historical_library() -> Path:
    out = WORK / "historical"
    out.mkdir()
    if os.name == "nt":
        flags = ["-shared", f"-Wl,--out-implib,{out / IMPORT_LIBRARY}"]
        name = "kit-Z.dll"
    elif sys.platform == "darwin":
        name = "libkit-Z.dylib"
        flags = ["-dynamiclib", f"-Wl,-install_name,@rpath/{name}"]
    else:
        name = "libkit-Z.so"
        flags = ["-shared", "-fPIC"]
    build(CXX, "-std=c++20", *STRICT, *flags, V1 / "provider.cpp", "-o", out / name)
    return out


def current_library(kind: str, source: str) -> Path:
    out = WORK / kind
    out.mkdir()
    path = out / "kit-Z.nb"
    path.write_text(source, encoding="utf-8")
    build(
        os.environ["NEBULA_BINARY"],
        "build",
        path,
        "--profile",
        "deep",
        "--mode",
        "release",
        "--warnings-as-errors",
        "--emit",
        kind,
        "--out-dir",
        out,
    )
    return out


def compile_host(
    label: str, include: Path, dialect: str, *, extra: bool = False
) -> Path:
    obj = WORK / f"{label}-{dialect}.o"
    if dialect == "c11":
        compiler = [CC, "-std=c11", "-Wstrict-prototypes"]
    else:
        compiler = [CXX, "-std=c++20", "-x", "c++"]
    if extra:
        compiler.append("-DWITH_EXTRA")
    build(*compiler, *STRICT, "-I", include, "-c", CASE / "consumer.c", "-o", obj)
    return obj


def link_shared(obj: Path, library: Path) -> Path:
    host = WORK / (obj.stem + ".exe")
    if os.name == "nt":
        flags = [library / IMPORT_LIBRARY]
    else:
        origin = "@executable_path" if sys.platform == "darwin" else "$ORIGIN"
        flags = ["-L", library, "-lkit-Z", f"-Wl,-rpath,{origin}"]
    build(CXX, obj, *flags, "-o", host)
    return host


def verify(host: Path, directory: Path, revision: int, expected: str) -> None:
    # Each copy runs beside the intended library. The host checks its revision
    # by direct call before touching the table, including on failed binds.
    image = shutil.copy2(host, directory / host.name)
    result = subprocess.run(
        [image, str(revision)],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        pass_fds=cooperative_posix_spawn_pass_fds(),
    )
    if result.returncode or result.stdout != expected + "\n" or result.stderr:
        raise AssertionError(f"unexpected v1 result: {result!r}")
    print(host.stem, directory.name, expected)


def main() -> None:
    verify_snapshot()
    historical = historical_library()
    dialects = ("c11", "c++20")
    frozen = [compile_host("frozen", V1, dialect) for dialect in dialects]
    linked = [link_shared(obj, historical) for obj in frozen]
    for host in linked:
        verify(host, historical, 1, "bound")

    original = (V1 / "kit-Z.nb").read_text(encoding="utf-8")
    source = original.replace("return 1 }", "return 2 }", 1)
    extension = "\n@export @abi_c\nfn z_extra() -> Int { return 42 }\n"
    static = current_library("staticlib", source)
    shared = current_library("sharedlib", source + extension)
    for dialect, obj, host in zip(dialects, frozen, linked, strict=True):
        verify(host, shared, 2, "bound")
        direct = WORK / f"static-{dialect}.exe"
        build(CXX, obj, static / "libkit-Z.a", "-o", direct)
        verify(direct, static, 2, "bound")

        current = link_shared(compile_host("current", static, dialect), shared)
        verify(current, shared, 2, "bound")
        verify(current, historical, 1, "bound")

        extended = link_shared(
            compile_host("extended", shared, dialect, extra=True), shared
        )
        verify(extended, shared, 2, "bound")
        verify(extended, historical, 1, "rejected")


if __name__ == "__main__":
    main()
