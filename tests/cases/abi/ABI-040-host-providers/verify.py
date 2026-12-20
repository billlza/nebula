"""Build the consumer and executable once. Replace only the adjacent provider."""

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

case = Path(__file__).parent
work = Path("work")
cc = [
    os.environ.get("CC", "clang"),
    "-std=c11",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-Wstrict-prototypes",
    "-pedantic",
]
cxx = os.environ.get("CXX", "clang++")
host = work / ("host.exe" if os.name == "nt" else "host")
archive = work / "consumer" / "libconsumer.a"


def build(args: list[str | Path]) -> None:
    result = subprocess.run(
        args, timeout=120, check=False, pass_fds=cooperative_posix_spawn_pass_fds()
    )
    if result.returncode == INFRASTRUCTURE_ERROR_RETURN_CODE:
        raise SystemExit(result.returncode)
    result.check_returncode()


def consumer(directory: str, source: str) -> Path:
    out = work / directory
    out.mkdir()
    filename = out / "consumer.nb"
    filename.write_text(source, encoding="utf-8")
    build(
        [
            os.environ["NEBULA_BINARY"],
            "build",
            filename,
            "--emit",
            "staticlib",
            "--panic",
            "unwind",
            "--warnings-as-errors",
            "--out-dir",
            out,
        ]
    )
    return out


def provider(label: str, headers: Path, implementation: str) -> Path:
    out = work / label
    out.mkdir()
    if os.name == "nt":
        target = out / "pricing.dll"
        flags = [
            "-shared",
            "-Wl,--export-all-symbols",
            f"-Wl,--out-implib,{out}/libpricing.dll.a",
        ]
    elif sys.platform == "darwin":
        target = out / "libpricing.dylib"
        flags = ["-dynamiclib", "-Wl,-install_name,@rpath/libpricing.dylib"]
    else:
        target = out / "libpricing.so"
        flags = ["-shared", "-fPIC", "-Wl,-soname,libpricing.so"]
    if label == "stale":
        flags.append("-DOLD_QUOTA")
    build([*cc, "-I", headers, case / implementation, *flags, "-o", target])
    return out


def link_host(headers: Path, first: Path) -> None:
    obj = work / "host.o"
    build([*cc, "-I", headers, "-c", case / "host.c", "-o", obj])
    if os.name == "nt":
        link = [first / "libpricing.dll.a"]
    else:
        origin = "@executable_path" if sys.platform == "darwin" else "$ORIGIN"
        link = ["-L", first, "-lpricing", f"-Wl,-rpath,{origin}"]
    build([cxx, obj, archive, *link, "-o", host])


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def verify(directory: Path, expected: str) -> None:
    executable = Path(shutil.copy2(host, directory / host.name))
    if digest(executable) != host_digest or digest(archive) != archive_digest:
        raise AssertionError("host or consumer rebuilt")
    result = subprocess.run(
        [executable, directory.name],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        pass_fds=cooperative_posix_spawn_pass_fds(),
    )
    if result.returncode == INFRASTRUCTURE_ERROR_RETURN_CODE:
        raise SystemExit(result.returncode)
    result.check_returncode()
    if result.stdout != expected + "\n" or result.stderr:
        raise AssertionError(result)
    print(expected)


source = (case / "consumer.nb").read_text(encoding="utf-8")
headers = consumer("consumer", source)
first = provider("addition", headers, "addition.c")
link_host(headers, first)
host_digest, archive_digest = digest(host), digest(archive)
verify(first, "addition 15 7")
# The replacement implementation did not exist at host link time.
verify(provider("multiplication", headers, "multiplication.c"), "multiplication 27 12")
# The callback table has the same byte width, but an unused method changed.
old = consumer(
    "old", source.replace("quota(value: T) -> Float", "quota(value: T) -> Int")
)
verify(provider("stale", old, "addition.c"), "stale rejected")
print("same executable and archive", host_digest, archive_digest)
