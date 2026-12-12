from __future__ import annotations

import os
from pathlib import Path
import stat
import sys

from .process_containment import (
    InvocationError,
    ProcessContainmentPolicy,
    run_contained_command,
)

if sys.platform == "darwin":
    import grp


OUTPUT_LIMIT_BYTES = 64 * 1024
PROBE_TIMEOUT_SECONDS = 20
_NO_DESCENDANT_EXEC = (
    "import os,resource,sys;"
    "resource.setrlimit(resource.RLIMIT_NPROC,(0,0));"
    "os.execve(sys.argv[1],sys.argv[1:],os.environ)"
)


class FreestandingToolchainFixtureError(RuntimeError):
    pass


def _fail(message: str) -> FreestandingToolchainFixtureError:
    return FreestandingToolchainFixtureError(message)


def _macos_admin_group() -> int | None:
    if sys.platform != "darwin":
        return None
    try:
        return grp.getgrnam("admin").gr_gid
    except KeyError:
        return None


def _validate_directory(path: Path) -> None:
    state = path.lstat()
    if not stat.S_ISDIR(state.st_mode):
        raise _fail(f"trusted executable ancestor is not a directory: {path}")
    if state.st_uid not in {0, os.geteuid()}:
        raise _fail(f"trusted executable ancestor is owned by another user: {path}")

    group_write = bool(state.st_mode & stat.S_IWGRP)
    world_write = bool(state.st_mode & stat.S_IWOTH)
    sticky = bool(state.st_mode & stat.S_ISVTX)
    if world_write and not sticky:
        raise _fail(f"trusted executable ancestor is non-sticky and world-writable: {path}")
    if group_write and not world_write and not sticky:
        admin_group = _macos_admin_group()
        if admin_group is None or state.st_gid != admin_group:
            boundary = (
                "the macOS administrator boundary"
                if sys.platform == "darwin"
                else "the owner-controlled boundary"
            )
            raise _fail(
                "trusted executable ancestor is non-sticky and group-writable outside "
                f"{boundary}: {path}"
            )


def _validate_directory_chain(path: Path) -> None:
    current = path
    while True:
        try:
            _validate_directory(current)
        except OSError as exc:
            raise _fail(f"could not inspect trusted executable ancestor {current}: {exc}") from exc
        if current.parent == current:
            return
        current = current.parent


def _reject_macos_quarantine_descriptor(descriptor: int, display_path: Path) -> None:
    if sys.platform != "darwin":
        return
    import ctypes
    import errno

    try:
        libc = ctypes.CDLL(None, use_errno=True)
        fgetxattr = libc.fgetxattr
        fgetxattr.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_uint32,
            ctypes.c_int,
        ]
        fgetxattr.restype = ctypes.c_ssize_t
        ctypes.set_errno(0)
        size = fgetxattr(descriptor, b"com.apple.quarantine", None, 0, 0, 0)
        error_number = ctypes.get_errno()
    except OSError as exc:
        raise _fail(
            f"could not inspect executable quarantine metadata {display_path}: {exc}"
        ) from exc
    if size >= 0:
        raise _fail(f"executable is quarantined and must not be probed: {display_path}")
    if error_number not in {errno.ENOATTR, errno.ENOTSUP}:
        raise _fail(
            f"could not inspect executable quarantine metadata {display_path}: "
            f"[{error_number}] {os.strerror(error_number)}"
        )


def _is_effectively_executable(state: os.stat_result) -> bool:
    effective_user = os.geteuid()
    if effective_user == 0:
        return bool(state.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))
    if state.st_uid == effective_user:
        return bool(state.st_mode & stat.S_IXUSR)
    effective_groups = {os.getegid(), *os.getgroups()}
    if state.st_gid in effective_groups:
        return bool(state.st_mode & stat.S_IXGRP)
    return bool(state.st_mode & stat.S_IXOTH)


def validate_open_executable(
    descriptor: int, role: str, display_path: Path
) -> os.stat_result:
    try:
        state = os.fstat(descriptor)
    except OSError as exc:
        raise _fail(f"could not inspect open {role} {display_path}: {exc}") from exc
    if not stat.S_ISREG(state.st_mode) or state.st_uid not in {0, os.geteuid()}:
        raise _fail(
            f"{role} must be a regular file owned by root or the effective user: {display_path}"
        )
    if state.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise _fail(
            f"{role} must not be group/world writable: "
            f"{display_path} (mode {stat.S_IMODE(state.st_mode):04o})"
        )
    if state.st_mode & (stat.S_ISUID | stat.S_ISGID):
        raise _fail(f"{role} must not be set-user-ID or set-group-ID: {display_path}")
    if not _is_effectively_executable(state):
        raise _fail(f"{role} is not executable: {display_path}")
    _reject_macos_quarantine_descriptor(descriptor, display_path)
    return state


def validate_executable_file(path: Path, role: str) -> Path:
    try:
        canonical = path.resolve(strict=True)
    except OSError as exc:
        raise _fail(f"could not inspect {role} {path}: {exc}") from exc
    flags = (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    descriptor = -1
    try:
        descriptor = os.open(canonical, flags)
        state = validate_open_executable(descriptor, role, canonical)
        current = canonical.lstat()
        if (state.st_dev, state.st_ino) != (current.st_dev, current.st_ino):
            raise _fail(f"{role} changed while it was being validated: {canonical}")
        access_options = (
            {"effective_ids": True} if os.access in os.supports_effective_ids else {}
        )
        if not os.access(canonical, os.X_OK, **access_options):
            raise _fail(f"{role} is not executable: {canonical}")
    except OSError as exc:
        raise _fail(f"could not inspect {role} {canonical}: {exc}") from exc
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    return canonical


def validate_trusted_compiler(path: Path) -> Path:
    canonical = validate_executable_file(path, "freestanding compiler")
    _validate_directory_chain(canonical.parent)
    return canonical


def resolve_toolchain_compiler(root_path: Path) -> tuple[Path, Path]:
    if not root_path.is_absolute():
        raise _fail("freestanding toolchain root must be absolute")
    try:
        root = root_path.resolve(strict=True)
    except OSError as exc:
        raise _fail(f"could not canonicalize freestanding toolchain root {root_path}: {exc}") from exc
    _validate_directory_chain(root)

    bin_directory = root / "bin"
    try:
        bin_state = bin_directory.lstat()
    except OSError as exc:
        raise _fail(f"could not inspect freestanding toolchain bin directory: {exc}") from exc
    if not stat.S_ISDIR(bin_state.st_mode):
        raise _fail(f"freestanding toolchain bin must be a real directory: {bin_directory}")
    _validate_directory_chain(bin_directory)

    compiler = validate_trusted_compiler(bin_directory / "clang++")
    try:
        compiler.relative_to(root)
    except ValueError as exc:
        raise _fail(f"freestanding compiler resolves outside its toolchain root: {compiler}") from exc
    return root, compiler


def bounded_command_output(
    command: list[str],
    purpose: str,
    environment: dict[str, str],
    cwd: Path | None = None,
    *,
    forbid_descendants: bool = False,
) -> str:
    launch_command = command
    if forbid_descendants:
        if os.geteuid() == 0:
            raise _fail(
                f"{purpose} cannot enforce its no-descendant boundary as root"
            )
        launch_command = [
            sys.executable,
            "-I",
            "-S",
            "-c",
            _NO_DESCENDANT_EXEC,
            *command,
        ]
    try:
        result = run_contained_command(
            launch_command,
            cwd=cwd,
            env=environment,
            shell=False,
            timeout_sec=PROBE_TIMEOUT_SECONDS,
            containment_policy=ProcessContainmentPolicy.TRUSTED_COOPERATIVE,
            max_captured_bytes=OUTPUT_LIMIT_BYTES,
        )
    except InvocationError as exc:
        raise _fail(f"{purpose} failed: {exc}") from exc
    rendered = (result.stdout + result.stderr).strip()
    if "[nebula-output-truncated]" in rendered:
        raise _fail(f"{purpose} exceeded the {OUTPUT_LIMIT_BYTES}-byte output limit")
    if result.timed_out:
        raise _fail(f"{purpose} exceeded the {PROBE_TIMEOUT_SECONDS}-second timeout")
    if not result.containment_complete:
        raise _fail(f"{purpose} ended without confirmed process containment")
    if result.returncode != 0:
        suffix = f": {rendered}" if rendered else ""
        raise _fail(f"{purpose} exited with status {result.returncode}{suffix}")
    return rendered


def probe_compiler(path: Path) -> None:
    compiler = validate_trusted_compiler(path)
    environment = {"LANG": "C", "LC_ALL": "C", "PATH": "/usr/bin:/bin", "TZ": "UTC"}
    version = bounded_command_output(
        [str(compiler), "--version"],
        "compiler version probe",
        environment,
        forbid_descendants=True,
    )
    if not version:
        raise _fail("compiler version probe produced no output")
    target = bounded_command_output(
        [str(compiler), "--target=x86_64-unknown-none", "--no-default-config", "-dumpmachine"],
        "compiler target probe",
        environment,
        forbid_descendants=True,
    )
    if target != "x86_64-unknown-none":
        raise _fail(f"compiler target probe returned an unexpected triple: {target}")
    bounded_command_output(
        [
            str(compiler), "--target=x86_64-unknown-none", "--no-default-config", "-std=c++20",
            "-x", "c++", "-ffreestanding", "-fintegrated-cc1",
            "-nostdinc", "-nostdinc++", "-m64", "-mabi=sysv",
            "-mno-red-zone", "-mno-80387", "-mno-mmx", "-mno-sse", "-mno-sse2",
            "-fsyntax-only", "/dev/null",
        ],
        "compiler frontend execution probe",
        environment,
        forbid_descendants=True,
    )


def _main(arguments: list[str]) -> int:
    if os.name == "nt":
        sys.stderr.write("freestanding toolchain policy helper is POSIX-only\n")
        return 2
    if len(arguments) != 2 or arguments[0] not in {
        "--resolve-toolchain-root", "--validate-compiler", "--probe-compiler"
    }:
        sys.stderr.write(
            "usage: freestanding_toolchain_policy.py "
            "(--resolve-toolchain-root ROOT | --validate-compiler PATH | --probe-compiler PATH)\n"
        )
        return 2
    try:
        if arguments[0] == "--resolve-toolchain-root":
            _, compiler = resolve_toolchain_compiler(Path(arguments[1]))
            print(compiler)
        elif arguments[0] == "--validate-compiler":
            validate_trusted_compiler(Path(arguments[1]))
        else:
            probe_compiler(Path(arguments[1]))
    except FreestandingToolchainFixtureError as exc:
        sys.stderr.write(f"untrusted freestanding toolchain: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
