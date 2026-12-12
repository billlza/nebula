"""Execution artifact references and descriptor-bound stream persistence."""

from __future__ import annotations

import errno
import hashlib
import os
import secrets
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .execution_models import ExecutionArtifactReference, ExecutionEvidence
from .execution_process import CapturedStream
from .identifiers import StableId


_DIRECTORY_FLAGS = (
    os.O_RDONLY
    | getattr(os, "O_CLOEXEC", 0)
    | getattr(os, "O_DIRECTORY", 0)
    | getattr(os, "O_NOFOLLOW", 0)
)
_FILE_FLAGS = (
    os.O_WRONLY
    | os.O_CREAT
    | os.O_EXCL
    | getattr(os, "O_CLOEXEC", 0)
    | getattr(os, "O_NOFOLLOW", 0)
)
_TEMP_NAME_ATTEMPTS = 32


@dataclass(frozen=True, slots=True)
class _DirectoryLink:
    parent_fd: int
    name: str
    child_fd: int
    identity: tuple[int, int, int]


@dataclass(slots=True)
class _DirectoryChain:
    descriptors: list[int]
    links: list[_DirectoryLink]

    @property
    def leaf_fd(self) -> int:
        return self.descriptors[-1]


def artifact_reference(
    identity: StableId, stream: str, capture: CapturedStream | None
) -> ExecutionArtifactReference | None:
    """Describe stored and fully observed bytes for one captured stream."""

    if capture is None:
        return None
    stored_digest = hashlib.sha256(capture.stored).hexdigest()
    return ExecutionArtifactReference(
        path=f"executions/{identity}.{stream}",
        sha256=stored_digest,
        observed_stream_sha256=capture.observed_digest,
        byte_count=len(capture.stored),
        observed_byte_count=capture.observed_count,
        truncated=len(capture.stored) < capture.observed_count,
    )


def persist_artifacts(
    artifact_directory: Path,
    evidence: ExecutionEvidence,
    stdout: bytes,
    stderr: bytes,
) -> None:
    """Persist bounded streams below one descriptor-bound directory chain."""

    if evidence.stdout_artifact is None or evidence.stderr_artifact is None:
        raise OSError("execution evidence has no artifact references")
    references = (
        (evidence.stdout_artifact, stdout),
        (evidence.stderr_artifact, stderr),
    )
    destinations = tuple(_artifact_filename(reference.path) for reference, _ in references)
    chain = _open_execution_directory(artifact_directory)
    owned_entries: dict[str, tuple[int, int, int]] = {}
    try:
        _validate_directory_chain(chain)
        for destination, (_, content) in zip(destinations, references, strict=True):
            _persist_one(chain, destination, content, owned_entries)
        _validate_directory_chain(chain)
    except OSError as error:
        cleanup_errors = _remove_owned_entries(chain.leaf_fd, owned_entries)
        if cleanup_errors:
            detail = "; ".join(cleanup_errors)
            raise OSError(
                errno.EIO,
                f"{error}; execution artifact cleanup failed: {detail}",
            ) from error
        raise
    finally:
        for descriptor in reversed(chain.descriptors):
            os.close(descriptor)


def _artifact_filename(reference_path: str) -> str:
    path = PurePosixPath(reference_path)
    if path.parent != PurePosixPath("executions") or path.name in {"", ".", ".."}:
        raise OSError("execution artifact reference is outside the executions directory")
    return path.name


def _open_execution_directory(artifact_directory: Path) -> _DirectoryChain:
    if (
        os.name != "posix"
        or not hasattr(os, "O_DIRECTORY")
        or not hasattr(os, "O_NOFOLLOW")
        or any(
            function not in os.supports_dir_fd
            for function in (os.open, os.mkdir, os.stat, os.rename, os.unlink)
        )
    ):
        raise OSError(
            errno.ENOTSUP,
            "descriptor-relative execution artifact persistence is unavailable",
        )
    path = Path(artifact_directory)
    if not path.is_absolute() or ".." in path.parts:
        raise OSError("execution artifact directory must be an absolute normalized path")

    descriptors: list[int] = []
    links: list[_DirectoryLink] = []
    try:
        descriptors.append(os.open(path.anchor, _DIRECTORY_FLAGS))
        for component in (*path.parts[1:], "executions"):
            parent_fd = descriptors[-1]
            try:
                os.mkdir(component, mode=0o777, dir_fd=parent_fd)
            except FileExistsError:
                pass
            before = os.stat(component, dir_fd=parent_fd, follow_symlinks=False)
            child_fd = os.open(component, _DIRECTORY_FLAGS, dir_fd=parent_fd)
            descriptors.append(child_fd)
            opened = os.fstat(child_fd)
            after = os.stat(component, dir_fd=parent_fd, follow_symlinks=False)
            identities = tuple(_directory_identity(value) for value in (before, opened, after))
            if not all(stat.S_ISDIR(value.st_mode) for value in (before, opened, after)) or len(
                set(identities)
            ) != 1:
                raise OSError(errno.ESTALE, "execution artifact directory changed while opening")
            links.append(
                _DirectoryLink(parent_fd, component, child_fd, identities[-1])
            )
        return _DirectoryChain(descriptors, links)
    except OSError:
        for descriptor in reversed(descriptors):
            os.close(descriptor)
        raise


def _validate_directory_chain(chain: _DirectoryChain) -> None:
    for link in chain.links:
        opened = os.fstat(link.child_fd)
        current = os.stat(link.name, dir_fd=link.parent_fd, follow_symlinks=False)
        if (
            not stat.S_ISDIR(opened.st_mode)
            or not stat.S_ISDIR(current.st_mode)
            or _directory_identity(opened) != link.identity
            or _directory_identity(current) != link.identity
        ):
            raise OSError(errno.ESTALE, "execution artifact directory identity changed")


def _persist_one(
    chain: _DirectoryChain,
    destination: str,
    content: bytes,
    owned_entries: dict[str, tuple[int, int, int]],
) -> None:
    _validate_directory_chain(chain)
    descriptor, temporary = _create_temporary(chain.leaf_fd, destination)
    owned_entries[temporary] = _object_identity(os.fstat(descriptor))
    try:
        _write_all(descriptor, content)
        os.fsync(descriptor)
        opened = os.fstat(descriptor)
        path_before = os.stat(
            temporary, dir_fd=chain.leaf_fd, follow_symlinks=False
        )
        if (
            not stat.S_ISREG(opened.st_mode)
            or _file_identity(opened) != _file_identity(path_before)
            or opened.st_size != len(content)
        ):
            raise OSError(errno.ESTALE, "execution artifact temporary file changed")
        _validate_directory_chain(chain)
        os.rename(
            temporary,
            destination,
            src_dir_fd=chain.leaf_fd,
            dst_dir_fd=chain.leaf_fd,
        )
        del owned_entries[temporary]
        owned_entries[destination] = _object_identity(opened)
        opened_after = os.fstat(descriptor)
        destination_after = os.stat(
            destination, dir_fd=chain.leaf_fd, follow_symlinks=False
        )
        if _file_identity(opened_after) != _file_identity(destination_after):
            raise OSError(errno.ESTALE, "execution artifact changed while replacing destination")
        owned_entries[destination] = _object_identity(opened_after)
        _validate_directory_chain(chain)
    finally:
        os.close(descriptor)


def _create_temporary(directory_fd: int, destination: str) -> tuple[int, str]:
    for _ in range(_TEMP_NAME_ATTEMPTS):
        name = f".{destination}.{os.getpid()}.{secrets.token_hex(8)}.tmp"
        try:
            return os.open(name, _FILE_FLAGS, 0o600, dir_fd=directory_fd), name
        except FileExistsError:
            continue
    raise OSError(errno.EEXIST, "could not allocate a unique artifact temporary file")


def _write_all(descriptor: int, content: bytes) -> None:
    remaining = memoryview(content)
    while remaining:
        try:
            written = os.write(descriptor, remaining)
        except InterruptedError:
            continue
        if written <= 0:
            raise OSError(errno.EIO, "execution artifact write made no progress")
        remaining = remaining[written:]


def _remove_owned_entries(
    directory_fd: int, entries: dict[str, tuple[int, int, int]]
) -> list[str]:
    errors: list[str] = []
    for name, expected_identity in reversed(tuple(entries.items())):
        try:
            current = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        except OSError as error:
            errors.append(f"{name}: {error}")
            continue
        if _object_identity(current) != expected_identity:
            errors.append(f"{name}: path identity changed before cleanup")
            continue
        try:
            os.unlink(name, dir_fd=directory_fd)
        except OSError as error:
            errors.append(f"{name}: {error}")
    return errors


def _directory_identity(value: os.stat_result) -> tuple[int, int, int]:
    return _object_identity(value)


def _object_identity(value: os.stat_result) -> tuple[int, int, int]:
    return (value.st_dev, value.st_ino, stat.S_IFMT(value.st_mode))


def _file_identity(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


__all__ = ["artifact_reference", "persist_artifacts"]
