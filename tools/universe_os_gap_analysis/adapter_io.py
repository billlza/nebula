"""Race-resistant reads of sources bound by a repository inventory."""

from __future__ import annotations

import hashlib
import os
import stat
import tomllib
from pathlib import Path, PurePosixPath

from .adapter_validation import fail
from .inventory_types import MAX_ADAPTER_BYTES, InventoryError
from .models import SourceInventoryEntry
from .snapshot_directories import read_snapshot_chunks as _read_snapshot_chunks


def resolve_repository_root(repo_root: Path) -> Path:
    """Resolve and validate the repository root used by an adapter run."""

    try:
        root = repo_root.expanduser().resolve(strict=True)
    except OSError as error:
        raise InventoryError(
            "INV-ADAPTER-ROOT", str(error), operation="resolve-adapter-root"
        ) from error
    if not root.is_dir():
        raise InventoryError(
            "INV-ADAPTER-ROOT",
            "adapter root is not a directory",
            operation="resolve-adapter-root",
        )
    return root


def index_inventory(
    entries: tuple[SourceInventoryEntry, ...],
) -> dict[str, SourceInventoryEntry]:
    """Validate inventory identity uniqueness and index entries by path."""

    by_path: dict[str, SourceInventoryEntry] = {}
    ids: set[str] = set()
    for entry in entries:
        if not isinstance(entry, SourceInventoryEntry):
            fail(
                "INV-ADAPTER-INVENTORY",
                "inventory contains an invalid entry",
                "validate-inventory",
            )
        path = str(entry.path)
        if path in by_path:
            fail(
                "INV-ADAPTER-DUPLICATE-PATH",
                f"duplicate inventory path: {path}",
                "validate-inventory",
                path,
            )
        if str(entry.id) in ids:
            fail(
                "INV-ADAPTER-DUPLICATE-ID",
                f"duplicate inventory ID: {entry.id}",
                "validate-inventory",
                path,
            )
        by_path[path] = entry
        ids.add(str(entry.id))
    return by_path


class InventoriedSourceReader:
    """Read only regular files whose content still matches the inventory hash."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def read(self, entry: SourceInventoryEntry) -> bytes:
        """Read a hash-bound source without following path-component symlinks."""

        relative = str(entry.path)
        if not entry.inspected:
            fail(
                "INV-ADAPTER-UNINSPECTED",
                "adapter source was not inspected by the Task 3.1 inventory",
                "read-inventoried-source",
                relative,
            )
        components = PurePosixPath(relative).parts
        root_flags = (
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_DIRECTORY", 0)
        )
        directory_flags = root_flags | getattr(os, "O_NOFOLLOW", 0)
        file_flags = (
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            parent_fd = os.open(self._root, root_flags)
        except OSError as error:
            raise InventoryError(
                "INV-ADAPTER-ROOT", str(error), operation="open-adapter-root"
            ) from error
        try:
            for component in components[:-1]:
                try:
                    child_fd = os.open(component, directory_flags, dir_fd=parent_fd)
                except OSError as error:
                    raise InventoryError(
                        "INV-ADAPTER-PATH",
                        str(error),
                        operation="open-adapter-parent-without-following-links",
                        path=relative,
                    ) from error
                os.close(parent_fd)
                parent_fd = child_fd
            try:
                before = os.stat(
                    components[-1], dir_fd=parent_fd, follow_symlinks=False
                )
                descriptor = os.open(components[-1], file_flags, dir_fd=parent_fd)
            except OSError as error:
                raise InventoryError(
                    "INV-ADAPTER-PATH",
                    str(error),
                    operation="open-inventoried-source-without-following-links",
                    path=relative,
                ) from error
            digest = hashlib.sha256()
            payload = bytearray()
            length = 0
            try:
                opened = os.fstat(descriptor)
                if opened.st_size > MAX_ADAPTER_BYTES:
                    fail(
                        "INV-ADAPTER-SOURCE-TOO-LARGE",
                        "adapter source exceeds the bounded parse limit of "
                        f"{MAX_ADAPTER_BYTES} bytes",
                        "bound-inventoried-source-read",
                        relative,
                    )
                for chunk in _read_snapshot_chunks(descriptor, opened.st_size):
                    length += len(chunk)
                    if length > MAX_ADAPTER_BYTES:
                        break
                    payload.extend(chunk)
                    digest.update(chunk)
                after = os.fstat(descriptor)
                if length > MAX_ADAPTER_BYTES or after.st_size > MAX_ADAPTER_BYTES:
                    fail(
                        "INV-ADAPTER-SOURCE-TOO-LARGE",
                        "adapter source grew beyond the bounded parse limit of "
                        f"{MAX_ADAPTER_BYTES} bytes",
                        "bound-inventoried-source-read",
                        relative,
                    )
                path_after = os.stat(
                    components[-1], dir_fd=parent_fd, follow_symlinks=False
                )
            except OSError as error:
                raise InventoryError(
                    "INV-ADAPTER-READ",
                    str(error),
                    operation="read-inventoried-source",
                    path=relative,
                ) from error
            finally:
                os.close(descriptor)
        finally:
            os.close(parent_fd)
        identities = {
            stat_identity(value) for value in (before, opened, after, path_after)
        }
        if (
            not stat.S_ISREG(before.st_mode)
            or len(identities) != 1
            or length != after.st_size
        ):
            fail(
                "INV-ADAPTER-CONTENT-DRIFT",
                "adapter source changed or ceased to be a regular file while being read",
                "verify-inventory-content-identity",
                relative,
            )
        if digest.hexdigest() != entry.content_hash:
            fail(
                "INV-ADAPTER-CONTENT-DRIFT",
                "source content no longer matches the Task 3.1 inventory hash",
                "verify-inventory-content-hash",
                relative,
            )
        return bytes(payload)

    def text(self, entry: SourceInventoryEntry) -> str:
        """Decode an inventoried source as strict UTF-8."""

        try:
            return self.read(entry).decode("utf-8", errors="strict")
        except UnicodeError as error:
            raise InventoryError(
                "INV-ADAPTER-DECODE",
                "adapter source is not valid UTF-8",
                operation="decode-inventoried-source",
                path=str(entry.path),
            ) from error


def parse_toml_manifest(text: str, path: str) -> dict[str, object]:
    """Read the same TOML structure for inventory anchors and case validation."""

    try:
        return tomllib.loads(text)
    except (ValueError, RecursionError) as error:
        is_case = PurePosixPath(path).name == "case.toml"
        raise InventoryError(
            "INV-CASE-PARSE" if is_case else "INV-MANIFEST-PARSE",
            str(error),
            operation="parse-case-manifest" if is_case else "parse-toml-manifest",
            path=path,
        ) from error


def stat_identity(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


__all__ = [
    "InventoriedSourceReader",
    "index_inventory",
    "parse_toml_manifest",
    "resolve_repository_root",
    "stat_identity",
]
