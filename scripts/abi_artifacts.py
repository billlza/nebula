"""Check and stage trusted inputs for the hosted ABI replay."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import BinaryIO

from release_lib import (
    SUPPORTED_TARGETS,
    ReleaseTarget,
    archive_name,
    sha256_file,
    staging_dir_name,
)
from release_manifest import checksum_bytes

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "lib"))
try:
    from process_containment import (
        INFRASTRUCTURE_ERROR_RETURN_CODE,
        InvocationError,
        ProcessContainmentPolicy,
        run_contained_command,
    )
finally:
    sys.path.pop(0)


def run(
    *command: str | Path, cwd: Path, timeout: int = 120, expected: str | None = None
) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DYLD_", "LD_"))}
    env.update(GH_NO_UPDATE_NOTIFIER="1", GH_PROMPT_DISABLED="1")
    policy = (
        ProcessContainmentPolicy.OS_ENFORCED_RECURSIVE
        if os.name == "nt"
        else ProcessContainmentPolicy.TRUSTED_COOPERATIVE
    )
    result = run_contained_command(
        [str(arg) for arg in command],
        cwd=cwd,
        shell=False,
        env=env,
        timeout_sec=timeout,
        containment_policy=policy,
        combine_stderr=False,
    )
    if (
        result.returncode == INFRASTRUCTURE_ERROR_RETURN_CODE
        or result.timed_out
        or not result.containment_complete
        or result.cleanup_after_exit_performed
    ):
        raise InvocationError(f"failed to complete {command!r}: {result!r}")
    if result.returncode:
        raise ValueError(
            f"{command!r} failed ({result.returncode}): {result.stdout}{result.stderr}"
        )
    stdout = result.stdout.replace("\r\n", "\n")
    if expected is not None and (stdout != expected or result.stderr):
        raise ValueError(f"expected {expected!r} from {command!r}, got {result!r}")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    return stdout


MIB = 1024 * 1024
HEX = r"[0-9a-f]{64}"


def copy_bytes(reader: BinaryIO, dest: Path, size: int) -> None:
    if not 0 <= size <= 128 * MIB:
        raise ValueError(f"file exceeds replay limit: {dest.name}")
    with dest.open("xb") as writer:
        while size:
            chunk = reader.read(min(size, MIB))
            if not chunk or writer.write(chunk) != len(chunk):
                raise OSError(f"incomplete copy: {dest.name}")
            size -= len(chunk)
        if reader.read(1):
            raise ValueError(f"input size changed: {dest.name}")


def snapshot(
    path: Path, dest: Path, *, digest: str | None = None, limit: int = 128 * MIB
) -> str:
    """Hash the private copy that will actually be verified or executed."""
    if ".." in path.parts or path.resolve(strict=True) != path.absolute():
        raise ValueError(f"invalid artifact path: {path}")
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or not 0 < info.st_size <= limit
    ):
        raise ValueError(f"expected a bounded regular file with one link: {path}")
    with path.open("rb") as reader:
        if not os.path.samestat(info, os.fstat(reader.fileno())):
            raise ValueError(f"artifact replaced: {path}")
        copy_bytes(reader, dest, info.st_size)
    actual = sha256_file(dest)
    if digest is not None and digest != actual:
        raise ValueError(f"SHA-256 mismatch for {path.name}, got {actual}")
    return actual


def image_target(image: Path, *, library: bool) -> ReleaseTarget:
    """Require thin native images. Determine the target from bytes, never the suffix."""
    if not image.is_file():
        raise ValueError(f"expected a native image file: {image}")
    with image.open("rb") as reader:
        head = reader.read(64)
        if len(head) == 64:
            if head[:4] == b"\xcf\xfa\xed\xfe":
                cpu = int.from_bytes(head[4:8], "little")
                kind = int.from_bytes(head[12:16], "little")
                architectures = {0x01000007: "x86_64", 0x0100000C: "arm64"}
                if cpu in architectures and kind == (6 if library else 2):
                    return SUPPORTED_TARGETS["darwin-" + architectures[cpu]]
            if head[:2] == b"MZ":
                reader.seek(int.from_bytes(head[60:64], "little"))
                pe = reader.read(26)
                if (
                    len(pe) == 26
                    and pe[:6] == b"PE\0\0\x64\x86"
                    and pe[24:] == b"\x0b\x02"
                ):
                    flags = int.from_bytes(pe[22:24], "little")
                    if flags & 2 and bool(flags & 0x2000) == library:
                        return SUPPORTED_TARGETS["windows-x86_64"]
            if (
                head[:7] == b"\x7fELF\x02\x01\x01"
                and int.from_bytes(head[18:20], "little") == 62
            ):
                # PIE executables and shared objects both use ET_DYN.
                kind = int.from_bytes(head[16:18], "little")
                reader.seek(int.from_bytes(head[32:40], "little"))
                count = int.from_bytes(head[56:58], "little")
                if (
                    kind in (2, 3)
                    and int.from_bytes(head[54:56], "little") == 56
                    and 0 < count < 1024
                ):
                    headers = reader.read(count * 56)
                    if len(headers) == count * 56:
                        interpreter = any(
                            headers[i : i + 4] == b"\x03\0\0\0"
                            for i in range(0, len(headers), 56)
                        )
                        if (kind == 3 and not interpreter) == library:
                            return SUPPORTED_TARGETS["linux-x86_64"]
    raise ValueError(
        f"unsupported native {'library' if library else 'executable'}: {image}"
    )


def native_target(image: Path) -> ReleaseTarget:
    target = image_target(image, library=False)
    platform = {"win32": "windows", "darwin": "darwin", "linux": "linux"}.get(
        sys.platform
    )
    if target.platform != platform:
        raise ValueError(f"non-native compiler {target.target} on {sys.platform}")
    return target


def check_image(image: Path, target: ReleaseTarget, *, library: bool) -> None:
    actual = image_target(image, library=library)
    if actual != target:
        raise ValueError(f"expected {target.target}, got {actual.target}: {image.name}")


def version_number(version: str) -> tuple[int, ...]:
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError(f"invalid release version: {version!r}")
    return tuple(map(int, version.split(".")))


def check_sums(raw: bytes, name: str, digest: str) -> None:
    entries = {}
    for line in raw.decode("ascii").splitlines():
        match = re.fullmatch(f"({HEX})  ([A-Za-z0-9][A-Za-z0-9._-]*)", line)
        if not match or match[2] in entries:
            raise ValueError("invalid or duplicate checksum entry")
        entries[match[2]] = match[1]
    if checksum_bytes(entries) != raw or entries.get(name) != digest:
        raise ValueError(f"invalid SHA256SUMS.txt for {name}")


def unpack(archive: Path, out: Path, stage: str, target: ReleaseTarget) -> Path:
    """Copy regular files into an empty tree without extracting archive metadata."""
    out.mkdir()
    seen: set[str] = set()
    total = 0

    def member(name: str, directory: bool, size: int) -> Path:
        nonlocal total
        parts = name.removesuffix("/").split("/")
        if parts[0] != stage or any(
            not re.fullmatch(r"[A-Za-z0-9._+-]+", p)
            or p.endswith(".")
            or re.fullmatch(r"(?i)(aux|con|nul|prn|com[0-9]|lpt[0-9])", p.split(".")[0])
            for p in parts
        ):
            raise ValueError(f"unsafe member path: {name!r}")
        key = "/".join(parts).casefold()
        if (
            key in seen
            or (directory and size)
            or (not directory and name.endswith("/"))
        ):
            raise ValueError(f"invalid or duplicate archive member: {name!r}")
        seen.add(key)
        total += size
        if len(seen) > 10000 or size < 0 or total > 512 * MIB:
            raise ValueError("release exceeds replay limits")
        path = out.joinpath(*parts)
        (path if directory else path.parent).mkdir(parents=True, exist_ok=True)
        return path

    if target.archive_kind == "zip":
        with zipfile.ZipFile(archive) as zf:
            for entry in zf.infolist():
                mode = entry.external_attr >> 16
                if entry.orig_filename != entry.filename or not (
                    stat.S_ISDIR(mode) if entry.is_dir() else stat.S_ISREG(mode)
                ):
                    raise ValueError(f"invalid ZIP member: {entry.filename!r}")
                path = member(entry.filename, entry.is_dir(), entry.file_size)
                if not entry.is_dir():
                    with zf.open(entry) as stream:
                        copy_bytes(stream, path, entry.file_size)
    else:
        with tarfile.open(archive, "r|gz") as tf:
            for item in tf:
                if not (item.isdir() or item.isfile()) or item.issparse():
                    raise ValueError(f"invalid tar member: {item.name!r}")
                path = member(item.name, item.isdir(), item.size)
                if item.isfile():
                    reader = tf.extractfile(item)
                    if reader is None:
                        raise ValueError(f"unreadable member: {item.name!r}")
                    with reader:
                        copy_bytes(reader, path, item.size)

    compiler = out / stage / "bin" / target.binary_name
    check_image(compiler, target, library=False)
    compiler.chmod(0o700)
    return compiler


def check_attestation(output: str, digest: str) -> None:
    # gh authenticates the signer, workflow and tag. Reject an empty success
    # (for example, an invocation recorder used in release helper tests).
    verified = json.loads(output)
    if not isinstance(verified, list) or not verified:
        raise ValueError("missing verified attestation")
    for entry in verified:
        result = entry.get("verificationResult") if isinstance(entry, dict) else None
        statement = result.get("statement") if isinstance(result, dict) else None
        if (
            not isinstance(statement, dict)
            or statement.get("predicateType") != "https://slsa.dev/provenance/v1"
        ):
            raise ValueError("missing verified SLSA provenance")
        subjects = statement.get("subject")
        if not isinstance(subjects, list) or not any(
            isinstance(subject, dict)
            and isinstance(subject.get("digest"), dict)
            and subject["digest"].get("sha256") == digest
            for subject in subjects
        ):
            raise ValueError("verified subject does not match artifact")


def release_compiler(
    directory: Path,
    target: ReleaseTarget,
    version: str,
    source_commit: str,
    archive_digest: str,
    trusted_root: Path,
    workspace: Path,
) -> Path:
    version_number(version)
    if not re.fullmatch(r"[a-f0-9]{40}", source_commit):
        raise ValueError("expected the full release source commit")
    if trusted_root.resolve().is_relative_to(directory.resolve()):
        raise ValueError(
            "the trusted root must be supplied independently of the release"
        )
    repository = (ROOT / "RELEASE_REPOSITORY").read_text(encoding="utf-8").strip()
    stage = staging_dir_name(version, target)
    name = archive_name(version, target)
    archive = workspace / name
    sums = workspace / "SHA256SUMS.txt"
    trust = workspace / "trusted_root.jsonl"
    snapshot(directory / name, archive, digest=archive_digest)
    snapshot(directory / sums.name, sums, limit=MIB)
    check_sums(sums.read_bytes(), name, archive_digest)
    snapshot(trusted_root, trust, limit=4 * MIB)
    for subject, bundle in (
        (archive, stage + ".provenance.intoto.jsonl"),
        (sums, "SHA256SUMS.txt.intoto.jsonl"),
    ):
        snapshot(directory / bundle, workspace / bundle, limit=4 * MIB)
        output = run(
            "gh",
            "attestation",
            "verify",
            subject,
            "--hostname",
            "github.com",
            "--repo",
            repository,
            "--signer-workflow",
            f"{repository}/.github/workflows/release.yml",
            "--source-ref",
            f"refs/tags/v{version}",
            "--source-digest",
            source_commit,
            "--deny-self-hosted-runners",
            "--bundle",
            workspace / bundle,
            "--custom-trusted-root",
            trust,
            "--format",
            "json",
            cwd=workspace,
            timeout=60,
        )
        check_attestation(output, sha256_file(subject))
    compiler = unpack(archive, workspace / "release", stage, target)
    run(
        compiler,
        "--version",
        cwd=workspace,
        timeout=20,
        expected=f"nebula v{version}\n",
    )
    return compiler
