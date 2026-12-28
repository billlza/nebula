"""Private staging, bounded tool execution and immutable transfers for the boot smoke."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import struct
import zipfile
from pathlib import Path

from lib.process_containment import ProcessContainmentPolicy, run_contained_command

MIB = 1024 * 1024
REPO = Path(__file__).resolve().parents[2]
BOOT = REPO / "boot/uos-x86_64-limine-v1"
PROFILE = json.loads(Path(__file__).with_name("tools.json").read_bytes())


class Rejected(ValueError):
    """A required input or result failed the smoke contract."""


def require(valid: bool, reason: str) -> None:
    if not valid:
        raise Rejected(reason)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def snapshot(
    source: Path, limit: int, digest: str | None = None, *, copy_to: Path | None = None
) -> bytes:
    """Use the bytes of one opened regular file. Never reopen an accepted pathname."""
    if digest is not None:
        require(
            bool(re.fullmatch("[0-9a-f]{64}", digest)), "expected a lowercase SHA-256"
        )
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode), f"expected regular file: {source.name}")
        require(0 < before.st_size <= limit, f"size out of bounds: {source.name}")
        if copy_to is None:
            data = stream.read(before.st_size)
            fingerprint = sha(data)
        else:
            require(digest is not None, "staged tool needs a pin")
            data = b""
            hasher = hashlib.sha256()
            left = before.st_size
            with copy_to.open("xb") as output:
                while left:
                    block = stream.read(min(MIB, left))
                    require(bool(block), "short read while staging tool")
                    output.write(block)
                    hasher.update(block)
                    left -= len(block)
            fingerprint = hasher.hexdigest()
        after = os.fstat(fd)
        require(
            stream.tell() == before.st_size
            and not stream.read(1)
            and before.st_size == after.st_size
            and before.st_mtime_ns == after.st_mtime_ns
            and before.st_ctime_ns == after.st_ctime_ns,
            f"input changed: {source.name}",
        )
    require(digest is None or fingerprint == digest, f"digest mismatch: {source.name}")
    return data


def stage_executable(source: Path, destination: Path, digest: str) -> None:
    snapshot(source, 512 * MIB, digest, copy_to=destination)
    destination.chmod(0o500)


def execute(
    cwd: Path,
    argv: list[str],
    timeout: int,
    *,
    libraries: Path | None = None,
    status: int = 0,
    serial: bytes | None = None,
    failures: dict[int, str] | None = None,
) -> bytes:
    # A closed environment also excludes user clang configs and QEMU plugins.
    env = {
        "HOME": str(cwd),
        "TMPDIR": str(cwd),
        "PATH": "/usr/bin:/bin",
        "LC_ALL": "C",
        "TZ": "UTC",
    }
    if libraries is not None:
        env["LD_LIBRARY_PATH"] = str(libraries)
    result = run_contained_command(
        argv,
        cwd=cwd,
        shell=False,
        env=env,
        timeout_sec=timeout,
        containment_policy=ProcessContainmentPolicy.TRUSTED_COOPERATIVE,
        combine_stderr=False,
        max_captured_bytes=64 * 1024,
    )
    label = Path(argv[0]).name
    require(not result.timed_out, f"{label} exceeded {timeout}s")
    require(
        result.containment_complete and not result.cleanup_after_exit_performed,
        f"{label} left live descendants or open streams",
    )
    if result.returncode != status:
        detail = (failures or {}).get(result.returncode, "unexpected status")
        raise Rejected(
            f"{label} exited {result.returncode}, expected {status} ({detail}): {result.stderr[:500]!r}"
        )
    if serial is not None:
        # Containment captures UTF-8 without newline translation. Any replacement
        # character or extra byte is different from the exact ASCII transcript.
        require(not result.stderr, f"emulator diagnostic: {result.stderr[:500]!r}")
        require(
            result.stdout.encode() == serial,
            f"unexpected COM1 data: {result.stdout[:96]!r}",
        )
    else:
        log = (result.stderr + result.stdout).lower()
        require(
            not any(
                x in log
                for x in (
                    "warning:",
                    ": warning ",
                    ": failure ",
                    ": fatal ",
                    "[nebula-output-truncated]",
                )
            ),
            f"{label} issued diagnostics: {log[:500]!r}",
        )

    return result.stdout.encode()


def canonical(value: dict) -> bytes:
    return (
        json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n"
    ).encode("ascii")


def receipt(stage: str, files: dict[str, bytes], evidence: dict) -> bytes:
    return canonical(
        {
            "version": 1,
            "stage": stage,
            "profile": sha(canonical(PROFILE)),
            "files": {k: sha(data) for k, data in files.items()},
            "evidence": evidence,
        }
    )


def archive(stage: str, files: dict[str, bytes], evidence: dict) -> bytes:
    require("receipt.json" not in files, "reserved receipt name")
    raw = io.BytesIO()
    members = {**files, "receipt.json": receipt(stage, files, evidence)}
    with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_STORED) as z:
        for name, data in sorted(members.items()):
            require(
                bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name)),
                "invalid member",
            )
            member = zipfile.ZipInfo(name)
            member.create_system = 3
            member.external_attr = 0o100600 << 16
            z.writestr(member, data)
    require(len(raw.getvalue()) <= 16 * MIB, "transfer exceeds size budget")
    return raw.getvalue()


def unpack(data: bytes, stage: str, names: set[str]) -> tuple[dict[str, bytes], dict]:
    # Bound the central directory before ZipFile allocates one object per
    # member. Our writer never emits a comment, ZIP64 or a multi-disk archive.
    end = struct.Struct("<4sHHHHIIH")
    require(end.size + 20 <= len(data) <= 16 * MIB, "invalid transfer size")
    magic, disk, start, count, total, size, offset, comment = end.unpack_from(
        data, -end.size
    )
    require(
        magic == b"PK\x05\x06"
        and disk == start == comment == 0
        and count == total == len(names) + 1
        and 0 < size <= 4096
        and offset + size + end.size == len(data)
        and data[-end.size - 20 : -end.size - 16] != b"PK\x06\x07",
        "invalid transfer directory",
    )
    try:
        return _read_members(data, stage, names)
    except (zipfile.BadZipFile, RecursionError) as exc:
        raise Rejected("corrupt transfer or excessively nested receipt") from exc


def _read_members(
    data: bytes, stage: str, names: set[str]
) -> tuple[dict[str, bytes], dict]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        require(
            z.namelist() == sorted(names | {"receipt.json"}),
            "unexpected bundle contents",
        )
        for entry in z.infolist():
            require(
                entry.compress_type == zipfile.ZIP_STORED
                and entry.flag_bits == 0
                and 0 < entry.file_size == entry.compress_size <= 12 * MIB,
                "invalid transfer member",
            )
        require(z.getinfo("receipt.json").file_size <= 16384, "oversized receipt")
        record = json.loads(z.read("receipt.json"))
        require(type(record) is dict, "invalid receipt")
        evidence = record.get("evidence")
        require(type(evidence) is dict, "invalid receipt evidence")
        files = {name: z.read(name) for name in names}
    require(
        data == archive(stage, files, evidence),
        "noncanonical bundle or digest mismatch",
    )
    return files, evidence


def publish(work: Path, out: Path, data: bytes) -> str:
    # The target receives a single complete inode, even on competing publication.
    # Staging is under out.parent, so there is no cross-device copy fallback.
    staging = work / "complete.zip"
    with staging.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    digest = sha(data)
    os.link(staging, out)
    return digest
