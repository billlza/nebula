"""Descriptor-relative, fail-closed repository inventory discovery."""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from .adapter_io import stat_identity
from .identifiers import RepositoryPath, stable_id
from .inventory_anchors import extract_stable_anchors
from .inventory_classification import classify_source_path
from .inventory_types import (
    MAX_ADAPTER_BYTES,
    REQUIRED_SOURCE_CATEGORIES,
    InventoryError,
)
from .models import (
    AssessmentRevision,
    ExecutionState,
    RevisionOrigin,
    SourceCategory,
    SourceInventoryEntry,
)
from .public_api_compat import bind_public_type

_PUBLIC_MODULE = f"{__package__}.inventory"
_IGNORED_DIRECTORY_NAMES = frozenset(
    {
        ".git",
        ".kiro",
        ".mypy_cache",
        ".pytest_cache",
        ".venv",
        "__pycache__",
        "node_modules",
    }
)
_IGNORED_TOP_LEVEL_PREFIXES = (
    "benchmark_results",
    "build",
    "dist",
    "generated_cpp",
    "tmp-",
    "work",
)


@dataclass(frozen=True, slots=True)
class _ReadResult:
    content_hash: str
    payload: bytes | None
    inspected: bool
    execution_state: ExecutionState
    execution_detail: str


class SourceInventoryDiscoverer:
    """Discover required repository evidence without commands or link traversal."""

    def discover(
        self,
        repo_root: Path,
        revision: AssessmentRevision,
        *,
        required_categories: Iterable[
            SourceCategory
        ] = REQUIRED_SOURCE_CATEGORIES,
    ) -> tuple[SourceInventoryEntry, ...]:
        if not isinstance(revision, AssessmentRevision):
            raise TypeError("revision must be an AssessmentRevision")
        root = self._validate_root(repo_root)
        required = frozenset(required_categories)
        if not all(isinstance(item, SourceCategory) for item in required):
            raise TypeError("required_categories must contain SourceCategory values")
        excluded = tuple(str(item.path) for item in revision.excluded_paths)
        origin = (
            RevisionOrigin.COMMITTED_REVISION
            if revision.worktree_clean
            else RevisionOrigin.CURRENT_WORKTREE
        )
        entries: list[SourceInventoryEntry] = []
        root_fd = self._open_root(root)
        try:
            for relative, kind in self._walk(root_fd, "", excluded):
                category = classify_source_path(relative)
                if category is None:
                    continue
                read = self._read(root_fd, relative, kind)
                anchors = self._anchors(relative, category, read.payload)
                entries.append(
                    SourceInventoryEntry(
                        id=stable_id("inventory", category.value, relative),
                        category=category,
                        path=relative,
                        revision_origin=origin,
                        inspected=read.inspected,
                        execution_state=read.execution_state,
                        execution_detail=read.execution_detail,
                        content_hash=read.content_hash,
                        stable_anchors=anchors,
                    )
                )
        finally:
            os.close(root_fd)

        covered = {entry.category for entry in entries if entry.inspected}
        missing = required - covered
        if missing:
            names = ", ".join(
                item.value for item in sorted(missing, key=lambda item: item.value)
            )
            raise InventoryError(
                "INV-REQUIRED-CATEGORY-MISSING",
                f"required source categories are missing or uninspectable: {names}",
                operation="validate-required-categories",
                missing_categories=missing,
            )
        return tuple(
            sorted(entries, key=lambda item: (item.category.value, str(item.path)))
        )

    @staticmethod
    def _validate_root(repo_root: Path) -> Path:
        try:
            root = repo_root.expanduser().resolve(strict=True)
        except OSError as error:
            raise InventoryError(
                "INV-ROOT-READ", str(error), operation="resolve-repository-root"
            ) from error
        if not root.is_dir():
            raise InventoryError(
                "INV-ROOT-INVALID",
                f"inventory root is not a directory: {root}",
                operation="resolve-repository-root",
            )
        return root

    @staticmethod
    def _open_root(root: Path) -> int:
        flags = (
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_DIRECTORY", 0)
        )
        try:
            return os.open(root, flags)
        except OSError as error:
            raise InventoryError(
                "INV-ROOT-READ", str(error), operation="open-repository-root"
            ) from error

    def _walk(
        self,
        directory_fd: int,
        prefix: str,
        excluded: tuple[str, ...],
    ) -> Iterator[tuple[RepositoryPath, str]]:
        try:
            with os.scandir(directory_fd) as iterator:
                directory_entries = sorted(
                    iterator, key=lambda item: os.fsencode(item.name)
                )
        except OSError as error:
            raise InventoryError(
                "INV-DIRECTORY-READ",
                str(error),
                operation="enumerate-directory",
                path=prefix or None,
            ) from error

        directory_flags = (
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        for entry in directory_entries:
            relative = self._validate_relative(
                entry.name if not prefix else f"{prefix}/{entry.name}"
            )
            if self._is_excluded(relative, excluded):
                continue
            try:
                metadata = entry.stat(follow_symlinks=False)
            except OSError as error:
                raise InventoryError(
                    "INV-PATH-READ",
                    str(error),
                    operation="inspect-directory-entry",
                    path=relative,
                ) from error
            if stat.S_ISLNK(metadata.st_mode):
                yield relative, "symlink"
                continue
            if stat.S_ISDIR(metadata.st_mode):
                if self._skip_directory(prefix, entry.name):
                    continue
                try:
                    child_fd = os.open(
                        entry.name, directory_flags, dir_fd=directory_fd
                    )
                except OSError as error:
                    raise InventoryError(
                        "INV-PATH-UNSAFE",
                        str(error),
                        operation="open-directory-without-following-links",
                        path=relative,
                    ) from error
                try:
                    yield from self._walk(child_fd, relative, excluded)
                finally:
                    os.close(child_fd)
                continue
            if stat.S_ISREG(metadata.st_mode):
                yield relative, "file"
                continue
            if classify_source_path(relative) is not None:
                raise InventoryError(
                    "INV-PATH-UNSUPPORTED",
                    "classified evidence path is neither a regular file nor a symbolic link",
                    operation="inspect-directory-entry",
                    path=relative,
                )

    @staticmethod
    def _validate_relative(relative: str) -> RepositoryPath:
        try:
            relative.encode("utf-8", errors="strict")
            return RepositoryPath(relative)
        except (UnicodeError, TypeError, ValueError) as error:
            raise InventoryError(
                "INV-PATH-INVALID",
                "repository entry is not a safe canonical UTF-8 relative path",
                operation="validate-repository-path",
                path=relative,
            ) from error

    @staticmethod
    def _is_excluded(relative: str, excluded: tuple[str, ...]) -> bool:
        return any(
            relative == item or relative.startswith(item + "/") for item in excluded
        )

    @staticmethod
    def _skip_directory(prefix: str, name: str) -> bool:
        if name in _IGNORED_DIRECTORY_NAMES:
            return True
        if prefix:
            return False
        return any(
            name.startswith(item)
            if item.endswith("-")
            else name == item or name.startswith(item + "-")
            for item in _IGNORED_TOP_LEVEL_PREFIXES
        )

    def _read(self, root_fd: int, relative: str, kind: str) -> _ReadResult:
        components = relative.split("/")
        parent_fd = os.dup(root_fd)
        directory_flags = (
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            for component in components[:-1]:
                try:
                    child_fd = os.open(
                        component, directory_flags, dir_fd=parent_fd
                    )
                except OSError as error:
                    raise InventoryError(
                        "INV-PATH-UNSAFE",
                        str(error),
                        operation="open-parent-without-following-links",
                        path=relative,
                    ) from error
                os.close(parent_fd)
                parent_fd = child_fd
            if kind == "symlink":
                return self._read_symlink(parent_fd, components[-1], relative)
            return self._read_regular(parent_fd, components[-1], relative)
        finally:
            os.close(parent_fd)

    @staticmethod
    def _read_symlink(parent_fd: int, name: str, relative: str) -> _ReadResult:
        try:
            before = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
            target = os.readlink(name, dir_fd=parent_fd)
            after = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except OSError as error:
            raise InventoryError(
                "INV-SYMLINK-READ",
                str(error),
                operation="hash-symbolic-link-without-following",
                path=relative,
            ) from error
        if not stat.S_ISLNK(before.st_mode) or stat_identity(before) != stat_identity(
            after
        ):
            raise InventoryError(
                "INV-CONTENT-DRIFT",
                "symbolic link changed while inventory was collected",
                operation="hash-symbolic-link-without-following",
                path=relative,
            )
        target_bytes = os.fsencode(target)
        return _ReadResult(
            content_hash=hashlib.sha256(target_bytes).hexdigest(),
            payload=None,
            inspected=False,
            execution_state=ExecutionState.NOT_RUN,
            execution_detail=(
                "skipped: symbolic link target bytes hashed without following the link"
            ),
        )

    @staticmethod
    def _read_regular(parent_fd: int, name: str, relative: str) -> _ReadResult:
        flags = (
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            before = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
            descriptor = os.open(name, flags, dir_fd=parent_fd)
        except OSError as error:
            raise InventoryError(
                "INV-FILE-READ", str(error), operation="open-file", path=relative
            ) from error
        digest = hashlib.sha256()
        payload = bytearray()
        length = 0
        try:
            opened = os.fstat(descriptor)
            while True:
                chunk = os.read(descriptor, 1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                length += len(chunk)
                if len(payload) <= MAX_ADAPTER_BYTES:
                    remaining = MAX_ADAPTER_BYTES + 1 - len(payload)
                    payload.extend(chunk[:remaining])
            after = os.fstat(descriptor)
            path_after = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except OSError as error:
            raise InventoryError(
                "INV-FILE-READ", str(error), operation="read-file", path=relative
            ) from error
        finally:
            os.close(descriptor)
        if (
            not stat.S_ISREG(before.st_mode)
            or len(
                {
                    stat_identity(item)
                    for item in (before, opened, after, path_after)
                }
            )
            != 1
            or length != after.st_size
        ):
            raise InventoryError(
                "INV-CONTENT-DRIFT",
                "file changed while inventory was collected",
                operation="read-file",
                path=relative,
            )
        if len(payload) > MAX_ADAPTER_BYTES:
            return _ReadResult(
                content_hash=digest.hexdigest(),
                payload=None,
                inspected=True,
                execution_state=ExecutionState.NOT_RUN,
                execution_detail=(
                    "content hash inspected; stable-anchor adapter skipped above "
                    f"{MAX_ADAPTER_BYTES} bytes"
                ),
            )
        return _ReadResult(
            content_hash=digest.hexdigest(),
            payload=bytes(payload),
            inspected=True,
            execution_state=ExecutionState.VALIDATED,
            execution_detail=(
                "content hash and stable anchors validated; no command was executed"
            ),
        )

    @staticmethod
    def _anchors(
        relative: str, category: SourceCategory, payload: bytes | None
    ) -> tuple[str, ...]:
        return extract_stable_anchors(relative, category, payload)


bind_public_type(SourceInventoryDiscoverer, _PUBLIC_MODULE)


__all__ = ["SourceInventoryDiscoverer"]
