"""Workspace identity and transaction markers for assessment publication."""

from __future__ import annotations

import hashlib
import os
import stat
import sys
from pathlib import Path

from .publication_ownership import _is_link_like

_MARKER_CONTENT = b"1\n"
_OWNER_MARKER = "workspace-v1"


def publication_workspace(output_dir: str | os.PathLike[str]) -> Path:
    """Return the exact internal workspace callers must exclude as output.

    The workspace is a deterministic sibling of the dedicated output root, is
    isolated per canonical output path, and stays on the same filesystem so
    generation renames cannot cross devices. Callers that fingerprint a source
    tree must exclude both the output root and this exact path.
    """

    destination = Path(output_dir).resolve(strict=False)
    if destination == destination.parent:
        raise ValueError("output directory must not be a filesystem root")
    key = hashlib.sha256(os.fsencode(destination)).hexdigest()[:24]
    # The digest creates a compact namespace; it is not an authenticity or
    # tamper-resistance mechanism.
    return destination.parent / f".assessment-publish-{key}"


def write_transaction_marker(path: Path) -> None:
    """Record the original output state before staging becomes recoverable."""

    with path.open("xb") as marker:
        marker.write(_MARKER_CONTENT)
        marker.flush()
        os.fsync(marker.fileno())


def transaction_marker_present(path: Path) -> bool:
    """Distinguish an absent marker from an unreadable or damaged marker."""

    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_size != len(_MARKER_CONTENT)
        or path.read_bytes() != _MARKER_CONTENT
    ):
        raise OSError(f"invalid publication transaction marker: {path}")
    return True


def generation_present(path: Path) -> bool:
    """Only a missing directory can stand for an absent generation."""

    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(metadata.st_mode) or _is_link_like(path):
        raise OSError(f"invalid publication generation directory: {path}")
    return True


def _fsync_directory(directory: Path) -> None:
    if sys.platform == "win32":
        return
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_DIRECTORY", 0)
    descriptor = os.open(directory, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def prepare_workspace(workspace: Path) -> None:
    workspace.mkdir(mode=0o700, exist_ok=True)
    if _is_link_like(workspace) or not workspace.is_dir():
        raise OSError(f"publication workspace is not a private directory: {workspace}")
    if sys.platform != "win32":
        metadata = workspace.stat()
        if metadata.st_uid != os.geteuid():
            raise PermissionError(
                f"publication workspace is not owned by the current user: {workspace}"
            )
        if stat.S_IMODE(metadata.st_mode) & 0o077:
            raise PermissionError(
                "publication workspace permits group or world access: "
                f"{workspace}"
            )

    owner = workspace / _OWNER_MARKER
    if not owner.exists():
        entries = tuple(workspace.iterdir())
        if entries:
            raise OSError(
                "refusing to claim non-empty publication workspace without "
                "owner marker: "
                f"{workspace}"
            )
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            descriptor = os.open(owner, flags, 0o600)
        except FileExistsError:
            pass
        else:
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            _fsync_directory(workspace)
            _fsync_directory(workspace.parent)
    if _is_link_like(owner) or not owner.is_file() or owner.stat().st_size != 0:
        raise OSError(f"invalid publication workspace owner marker: {owner}")
