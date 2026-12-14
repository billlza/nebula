from __future__ import annotations

import os
import shutil
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .freestanding_toolchain_policy import (
    FreestandingToolchainFixtureError,
    bounded_command_output,
    resolve_toolchain_compiler,
    validate_executable_file,
    validate_open_executable,
    validate_trusted_compiler,
)

FREESTANDING_TOOLCHAIN_TAG = "freestanding-toolchain"
_EXECUTABLE_LIMIT_BYTES = 512 * 1024 * 1024


def _fail(message: str) -> FreestandingToolchainFixtureError:
    return FreestandingToolchainFixtureError(message)


@dataclass(frozen=True)
class PreparedFreestandingToolchain:
    toolchain_root: Path
    binary: Path


def _identity(state: os.stat_result) -> tuple[int, ...]:
    return (
        state.st_dev,
        state.st_ino,
        state.st_mode,
        state.st_uid,
        state.st_gid,
        state.st_nlink,
        state.st_size,
        state.st_mtime_ns,
        state.st_ctime_ns,
    )


def _remove_created_destination(
    destination: Path, created_identity: tuple[int, int] | None
) -> None:
    if created_identity is None:
        return
    try:
        current = destination.lstat()
    except FileNotFoundError:
        return
    if (current.st_dev, current.st_ino) != created_identity:
        raise OSError("incomplete executable fixture destination identity changed")
    destination.unlink()


def _copy_executable(source: Path, destination: Path) -> None:
    canonical = validate_executable_file(source, "executable fixture source")
    source_flags = (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    source_descriptor = -1
    destination_descriptor = -1
    created_destination_identity: tuple[int, int] | None = None
    try:
        source_descriptor = os.open(canonical, source_flags)
        with os.fdopen(source_descriptor, "rb") as source_stream:
            source_descriptor = -1
            # The source may intentionally live below a caller-selected unsafe
            # ancestor. The exact opened descriptor, not the pre-open path, is
            # therefore the authoritative owner/mode/quarantine boundary.
            source_before = validate_open_executable(
                source_stream.fileno(), "executable fixture source", canonical
            )
            if source_before.st_size < 1 or source_before.st_size > _EXECUTABLE_LIMIT_BYTES:
                raise _fail(
                    "executable fixture source size is outside the supported range: "
                    f"{canonical} ({source_before.st_size} bytes)"
                )
            if _identity(source_before) != _identity(canonical.lstat()):
                raise _fail(f"executable fixture source changed before copying: {canonical}")
            destination_descriptor = os.open(
                destination,
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | getattr(os, "O_CLOEXEC", 0)
                | getattr(os, "O_NOFOLLOW", 0),
                0o700,
            )
            destination_state = os.fstat(destination_descriptor)
            created_destination_identity = (
                destination_state.st_dev,
                destination_state.st_ino,
            )
            with os.fdopen(destination_descriptor, "wb") as destination_stream:
                destination_descriptor = -1
                copied = 0
                while True:
                    chunk = source_stream.read(1024 * 1024)
                    if not chunk:
                        break
                    copied += len(chunk)
                    if copied > _EXECUTABLE_LIMIT_BYTES:
                        raise _fail("executable fixture source grew beyond the supported size")
                    if destination_stream.write(chunk) != len(chunk):
                        raise _fail("short write while creating executable fixture")
                destination_stream.flush()
                os.fchmod(destination_stream.fileno(), 0o700)
                os.fsync(destination_stream.fileno())
            source_after = os.fstat(source_stream.fileno())
            if (
                _identity(source_before) != _identity(source_after)
                or copied != source_before.st_size
            ):
                raise _fail(f"executable fixture source changed while copying: {canonical}")
    except BaseException as exc:
        try:
            _remove_created_destination(destination, created_destination_identity)
        except OSError as cleanup_exc:
            detail = f"failed to remove incomplete executable fixture {destination}: {cleanup_exc}"
            if not isinstance(exc, Exception):
                exc.add_note(detail)
            else:
                raise _fail(f"executable fixture copy failed: {exc}; {detail}") from exc
        raise
    finally:
        if destination_descriptor >= 0:
            os.close(destination_descriptor)
        if source_descriptor >= 0:
            os.close(source_descriptor)

    validate_trusted_compiler(destination)


def _darwin_toolchain_root(selected: str) -> Path:
    if not selected or "\0" in selected or len(selected.splitlines()) != 1:
        raise _fail("invalid macOS developer directory selection")
    developer = Path(selected)
    if not developer.is_absolute():
        raise _fail("macOS developer directory must be absolute")
    if developer.name == "CommandLineTools":
        return developer / "usr"
    return developer / "Toolchains" / "XcodeDefault.xctoolchain" / "usr"


def _discover_compiler() -> Path:
    if sys.platform == "darwin":
        environment = {
            "LANG": "C",
            "LC_ALL": "C",
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "TZ": "UTC",
        }
        # A cold xcrun lookup can spawn xcodebuild. Query only the selected
        # directory so discovery works within the same limit as the probes.
        selected = bounded_command_output(
            ["/usr/bin/xcode-select", "--print-path"],
            "macOS developer directory discovery",
            environment,
            forbid_descendants=True,
        )
        _, compiler = resolve_toolchain_compiler(_darwin_toolchain_root(selected))
        return compiler

    discovered = shutil.which("clang++")
    if discovered is None:
        raise _fail(
            "freestanding contract tests require clang++ or an explicit "
            "NEBULA_FREESTANDING_TOOLCHAIN_ROOT"
        )
    return validate_trusted_compiler(Path(discovered))


def _probe_root(root: Path, tests_root: Path) -> None:
    resolver = tests_root / "lib" / "resolve_freestanding_toolchain_root.sh"
    environment = {
        "LANG": "C",
        "LC_ALL": "C",
        "NEBULA_FREESTANDING_TOOLCHAIN_ROOT": str(root),
        "NEBULA_TEST_PYTHON": sys.executable,
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "TZ": "UTC",
    }
    bounded_command_output(
        ["/bin/sh", str(resolver), "--probe-capabilities"],
        "freestanding toolchain capability probe",
        environment,
        cwd=tests_root.parent,
    )


def _requires_fixture(cases: list[dict[str, Any]]) -> bool:
    return any(FREESTANDING_TOOLCHAIN_TAG in case.get("tags", ()) for case in cases)


@contextmanager
def prepared_freestanding_toolchain(
    cases: list[dict[str, Any]], tests_root: Path, binary: Path
) -> Iterator[PreparedFreestandingToolchain | None]:
    if not _requires_fixture(cases) or os.name == "nt":
        yield None
        return

    with tempfile.TemporaryDirectory(prefix="nebula-freestanding-toolchain-") as temp_dir:
        fixture_root = Path(temp_dir)
        private_binary = fixture_root / "nebula"
        # The caller selected these exact test bytes. The descriptor-bound copy
        # stabilizes them under a private ancestor without turning that test
        # artifact into release-provenance evidence.
        _copy_executable(binary, private_binary)

        explicit = os.environ.get("NEBULA_FREESTANDING_TOOLCHAIN_ROOT", "")
        if explicit:
            requested = Path(explicit)
            toolchain_root, _ = resolve_toolchain_compiler(requested)
        else:
            compiler = _discover_compiler()
            toolchain_root = fixture_root / "toolchain"
            bin_directory = toolchain_root / "bin"
            toolchain_root.mkdir(mode=0o700)
            bin_directory.mkdir(mode=0o700)
            # Command schema x86_64-none-clang-cxx20-v4 uses -nostdinc/-nostdinc++
            # and does not link. Its exact black-box probe below is the contract;
            # a future schema that consumes Clang resources must materialize and
            # validate that resource tree rather than falling back silently.
            _copy_executable(compiler, bin_directory / "clang++")

        _probe_root(toolchain_root, tests_root)
        yield PreparedFreestandingToolchain(toolchain_root, private_binary)
