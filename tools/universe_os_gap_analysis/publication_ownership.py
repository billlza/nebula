"""Fail-closed ownership checks for whole-generation assessment outputs."""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .snapshot_directories import read_snapshot_chunks as _read_snapshot_chunks

OUTPUT_OWNER_MARKER = ".universe-os-assessment-owner"
_MARKER_VERSION = b"nebula-universe-os-assessment-output-v1\n"


@dataclass(frozen=True, slots=True)
class _OwnershipArtifact:
    name: str
    content: bytes


def ownership_artifact(destination: Path) -> _OwnershipArtifact:
    """Return the private marker stored with a managed output generation."""

    return _OwnershipArtifact(
        name=OUTPUT_OWNER_MARKER,
        content=_marker_content(destination),
    )


def validate_output_ownership(destination: Path) -> None:
    """Accept only a missing, empty, or correctly owned output directory.

    The marker prevents accidental replacement of a caller-misdirected non-empty
    directory. It is a Level 1 reliability check, not authentication and not a
    defense against a same-user attacker who can rewrite both files and marker.
    """

    if _is_link_like(destination):
        raise OSError(
            f"output directory final component must not be a link: {destination}"
        )
    if not destination.exists():
        return
    if not destination.is_dir():
        raise NotADirectoryError(f"output path is not a directory: {destination}")
    if not any(destination.iterdir()):
        return

    marker = destination / OUTPUT_OWNER_MARKER
    expected = _marker_content(destination)
    try:
        metadata = marker.lstat()
    except OSError as error:
        raise OSError(
            "refusing to replace a non-empty output directory without its "
            f"valid {OUTPUT_OWNER_MARKER} marker: {destination}"
        ) from error
    if not _marker_matches(marker, metadata, expected):
        raise OSError(
            "refusing to replace a non-empty output directory with an invalid "
            f"ownership marker: {destination}"
        )


def _marker_matches(path: Path, metadata: os.stat_result, expected: bytes) -> bool:
    """Check one fixed-size marker without accepting a prefix or a replacement."""

    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_size != len(expected)
        or _is_link_like(path)
    ):
        return False
    flags = (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    descriptor = os.open(path, flags)
    try:
        identity = _stat_identity(metadata)
        if _stat_identity(os.fstat(descriptor)) != identity:
            return False
        content = b"".join(_read_snapshot_chunks(descriptor, len(expected)))
        return (
            content == expected
            and _stat_identity(os.fstat(descriptor)) == identity
            and _stat_identity(path.lstat()) == identity
        )
    finally:
        os.close(descriptor)


def validate_repository_output_boundary(repo_root: Path, output_dir: Path) -> None:
    """Reject an output that is the repository itself or one of its ancestors."""

    repository = repo_root.expanduser().resolve(strict=False)
    output = output_dir.expanduser().resolve(strict=False)
    try:
        repository.relative_to(output)
    except ValueError:
        return
    raise ValueError(
        "output directory must not be the repository root or an ancestor of it"
    )


def _marker_content(destination: Path) -> bytes:
    normalized = os.path.normcase(os.fspath(destination.resolve(strict=False)))
    # This digest is only a compact accidental-misrouting check. It does not
    # authenticate the directory or protect it from a same-user modification.
    identity = hashlib.sha256(os.fsencode(normalized)).hexdigest().encode("ascii")
    return _MARKER_VERSION + b"normalized-path-sha256=" + identity + b"\n"


def _stat_identity(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev, value.st_ino, value.st_mode, value.st_size,
        value.st_mtime_ns, value.st_ctime_ns,
    )


def _is_link_like(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or (is_junction is not None and is_junction())


__all__ = [
    "OUTPUT_OWNER_MARKER",
    "ownership_artifact",
    "validate_output_ownership",
    "validate_repository_output_boundary",
]
