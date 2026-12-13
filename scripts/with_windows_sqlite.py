"""Prepare the compiler, PowerShell and verified SQLite for Windows contract jobs."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

VERSION = "3.55.0"
HOST = "www.sqlite.org"
ARCHIVE = "/2026/sqlite-dll-win-x64-3550000.zip"
# Published at https://www.sqlite.org/download.html for this exact zip.
SHA3_256 = "5f7a30b2c16df8173222e9f2d32713ee894c0b8bc71e378d5880043ed3820a14"
LIMIT = 8 * 1024 * 1024


def download() -> bytes:
    connection = http.client.HTTPSConnection(HOST, timeout=60)
    try:
        connection.request("GET", ARCHIVE)
        with connection.getresponse() as response:
            if response.status != 200:
                raise RuntimeError(f"SQLite download returned HTTP {response.status}")
            archive = response.read(LIMIT + 1)
            if len(archive) > LIMIT:
                raise ValueError("SQLite download exceeded its size limit")
            return archive
    finally:
        connection.close()


def stage_sqlite(archive: bytes, directory: Path) -> Path:
    if hashlib.sha3_256(archive).hexdigest() != SHA3_256:
        raise ValueError(f"SQLite {VERSION} archive SHA3-256 mismatch")
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        entry = package.getinfo("sqlite3.dll")
        if not 0 < entry.file_size <= LIMIT:
            raise ValueError("unexpected SQLite DLL size")
        binary = package.read(entry)
    target = directory / "sqlite3.dll"
    with target.open("xb") as output:
        if output.write(binary) != len(binary):
            raise OSError("incomplete SQLite DLL write")
    return target


def stage_compiler_runtime(binary: Path) -> None:
    # A missing-tool contract intentionally clears PATH. Its compiler still
    # needs the same runtime DLLs that ship alongside a released executable.
    from release_lib import bundle_windows_runtime_deps

    compiler = binary.resolve(strict=True)
    libraries = bundle_windows_runtime_deps(compiler, compiler.parent)
    print(f"Staged {len(libraries)} Windows compiler runtime libraries", flush=True)
    subprocess.run(
        [str(compiler), "--version"],
        env=dict(os.environ, PATH=""),
        check=True,
        timeout=30,
    )


def installer_shell_directory() -> Path:
    # MSYS2's minimal PATH excludes the hosted runner's PowerShell 7 installation.
    # Expose just that directory to contract tests, without inheriting the host PATH.
    executable = Path(os.environ["ProgramFiles"]) / "PowerShell" / "7" / "pwsh.exe"
    subprocess.run(
        [str(executable), "-NoProfile", "-NonInteractive", "-Command", "$PSVersionTable.PSVersion.ToString()"],
        check=True,
        timeout=30,
    )
    return executable.parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, help="stage and verify this compiler with PATH cleared")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="test command and arguments")
    args = parser.parse_args()
    if not args.command:
        parser.error("a test command is required")
    env = os.environ.copy()
    if args.compiler is not None:
        stage_compiler_runtime(args.compiler)
        env["PATH"] += os.pathsep + str(installer_shell_directory())
    with tempfile.TemporaryDirectory(prefix="nebula-sqlite-") as directory:
        path = stage_sqlite(download(), Path(directory))
        print(f"Verified SQLite {VERSION} for Windows x64 at {path}", flush=True)
        env["PATH"] = directory + os.pathsep + env["PATH"]
        return subprocess.run(args.command, check=False, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
