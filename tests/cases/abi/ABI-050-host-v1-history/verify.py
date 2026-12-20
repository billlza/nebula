"""Cross independent v1 callers, providers and adapter libraries."""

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

# Pin the old compiler's inputs and output only. Allow Windows checkouts.
SNAPSHOTS = {
    "kit-Z.nb": "19416a16c6a298d03097a039ccbed5208e66f15046e6860896b0f290e663d540",
    "kit-Z.h": "56faa6085810cd715f40c4c6a0e30af95472dc9e36f38d8b7d521cdab60e32ea",
    "adapter.cpp": "c337c8d04c30fed229bbf6cf5cd85b8c994cf4014fc2d634d7f517e91f2a9dd9",
}

# (caller header, provider header, adjacent library -> expected result).
# Each row links one executable. Only the library changes across its runs.
MATRIX = (
    (
        "frozen",
        "frozen",
        {"frozen": "1", "current": "2", "swapped": "entry", "quota": "entry"},
    ),
    ("current", "current", {"current": "2", "frozen": "1"}),
    ("frozen", "current", {"frozen": "1", "current": "2"}),
    ("current", "frozen", {"current": "2", "frozen": "1"}),
    ("swapped", "frozen", {"swapped": "2", "frozen": "entry"}),
    ("quota", "quota", {"quota": "2", "frozen": "entry"}),
    ("frozen", "quota", {"frozen": "provider", "current": "provider"}),
    ("quota", "frozen", {"quota": "provider"}),
)


def check_history() -> None:
    for name, digest in SNAPSHOTS.items():
        actual = sha256((V1 / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if actual != digest:
            raise AssertionError(f"historical {name} changed: SHA-256 {actual}")


def run(*command: str | Path, expected: str | None = None) -> None:
    result = subprocess.run(
        command,
        timeout=120 if expected is None else 20,
        capture_output=expected is not None,
        text=True,
        check=False,
        pass_fds=cooperative_posix_spawn_pass_fds(),
    )
    if result.returncode == INFRASTRUCTURE_ERROR_RETURN_CODE:
        raise SystemExit(result.returncode)
    if expected is not None and (
        result.returncode or result.stdout != expected + "\n" or result.stderr
    ):
        raise AssertionError(f"expected {expected}: {result!r}")
    result.check_returncode()


def historical_library() -> None:
    out = WORK / "frozen"
    out.mkdir()
    if os.name == "nt":
        flags = ["-shared", f"-Wl,--out-implib,{out / IMPORT_LIBRARY}"]
        name = "kit-Z.dll"
    elif sys.platform == "darwin":
        name = "libkit-Z.dylib"
        flags = ["-dynamiclib", f"-Wl,-install_name,@rpath/{name}"]
    else:
        name = "libkit-Z.so"
        flags = ["-shared", "-fPIC", f"-Wl,-soname,{name}"]
    run(CXX, "-std=c++20", *STRICT, *flags, V1 / "adapter.cpp", "-o", out / name)


def current_library(label: str, source: str) -> None:
    out = WORK / label
    out.mkdir()
    path = out / "kit-Z.nb"
    path.write_text(source, encoding="utf-8")
    run(
        os.environ["NEBULA_BINARY"],
        "build",
        path,
        "--profile",
        "deep",
        "--mode",
        "release",
        "--warnings-as-errors",
        "--emit",
        "sharedlib",
        "--panic",
        "unwind",
        "--out-dir",
        out,
    )


def compile_object(role: str, header: str, dialect: str) -> Path:
    include = V1 if header == "frozen" else WORK / header
    obj = WORK / f"{role}-{header}-{dialect}.o"
    if dialect == "c11":
        flags = [CC, "-std=c11", "-Wstrict-prototypes"]
    else:
        flags = [CXX, "-std=c++20", "-x", "c++"]
    if header == "swapped":
        flags.append("-DSWAPPED")
    if header == "quota":
        flags.append("-DINTEGER_QUOTA")
    run(*flags, *STRICT, "-I", include, "-c", CASE / f"{role}.c", "-o", obj)
    return obj


def verify_matrix(caller_language: str, provider_language: str) -> None:
    hosts = {
        name: compile_object("host", name, caller_language)
        for name in ("frozen", "current", "swapped", "quota")
    }
    providers = {
        name: compile_object("provider", name, provider_language)
        for name in ("frozen", "current", "quota")
    }
    for caller, provider, targets in MATRIX:
        exe = WORK / f"{caller_language}-{caller}-{provider}.exe"
        library = WORK / caller
        if os.name == "nt":
            link = [library / IMPORT_LIBRARY]
        else:
            origin = "@executable_path" if sys.platform == "darwin" else "$ORIGIN"
            link = ["-L", library, "-lkit-Z", f"-Wl,-rpath,{origin}"]
        run(CXX, hosts[caller], providers[provider], *link, "-o", exe)
        for target, outcome in targets.items():
            image = Path(shutil.copy2(exe, WORK / target / exe.name))
            expected = (
                f"revision {outcome}"
                if outcome in ("1", "2")
                else f"{outcome} rejected"
            )
            run(image, outcome, expected=expected)
            print(exe.stem, target, expected)


def main() -> None:
    check_history()
    historical_library()
    source = (V1 / "kit-Z.nb").read_text(encoding="utf-8")
    current = (
        source.replace(
            "  fn quota(item: T) -> Float\n  fn mark(item: T)",
            "  fn mark(item: T)\n  fn quota(item: T) -> Float",
        )
        .replace("item: T", "receiver: T")
        .replace(" + 1", " + 2")
    )
    current_library("current", current)
    current_library(
        "swapped",
        current.replace(
            "dyn<Meter>, value: Int, scale: Float, active: Bool",
            "dyn<Meter>, value: Int, active: Bool, scale: Float",
        ),
    )
    current_library(
        "quota",
        current.replace("quota(receiver: T) -> Float", "quota(receiver: T) -> Int"),
    )
    verify_matrix("c11", "c++20")
    verify_matrix("c++20", "c11")


if __name__ == "__main__":
    main()
