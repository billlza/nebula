#!/usr/bin/env python3
from __future__ import annotations

import errno
import os
import secrets
import shutil
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Literal

from registry_archive import ArchiveLimits, TreeSnapshot, snapshot_tree
from registry_contract import PackageIdentity
from registry_resources import (
    MAX_ARCHIVE_BYTES,
    MAX_ARCHIVE_ENTRIES,
    MAX_ARCHIVE_EXPANDED_BYTES,
    MAX_ARCHIVE_PATH_BYTES,
)


LOCK_TIMEOUT_SECONDS = 30.0
CLEANUP_LIMITS = ArchiveLimits(
    max_entries=MAX_ARCHIVE_ENTRIES + 4,
    max_total_bytes=MAX_ARCHIVE_EXPANDED_BYTES + MAX_ARCHIVE_BYTES,
    max_path_bytes=MAX_ARCHIVE_PATH_BYTES + len("payload/"),
)


class RegistryTransactionError(RuntimeError):
    """A registry transaction failed without being reported as successful."""


class RegistryContainmentError(RegistryTransactionError):
    """A managed path could not be proven to remain inside the registry root."""


class RegistryBusyError(RegistryTransactionError):
    """A package lock did not become available within the bounded wait."""


class RegistryConflictError(RegistryTransactionError):
    """An immutable package identity already exists with different contents."""


class RegistryRollbackError(RegistryTransactionError):
    """A failed replacement could not restore the previous committed tree."""


class RegistryCleanupError(RegistryTransactionError):
    """Transaction-owned state remains after an otherwise completed operation."""


def _is_reparse(status: os.stat_result) -> bool:
    attributes = getattr(status, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_flag)


def _plain_directory(path: Path) -> bool:
    try:
        status = path.lstat()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise RegistryContainmentError(f"cannot inspect registry directory: {path}") from exc
    if stat.S_ISLNK(status.st_mode) or _is_reparse(status) or not stat.S_ISDIR(status.st_mode):
        raise RegistryContainmentError(f"registry path is not a plain directory: {path}")
    return True


def _ensure_plain_directory(path: Path, *, mode: int = 0o700) -> None:
    if not _plain_directory(path):
        try:
            path.mkdir(mode=mode, parents=True, exist_ok=False)
        except FileExistsError:
            _plain_directory(path)
        except OSError as exc:
            raise RegistryContainmentError(f"cannot create registry directory: {path}") from exc
    try:
        os.chmod(path, mode)
    except OSError as exc:
        raise RegistryContainmentError(f"cannot set registry directory permissions: {path}") from exc


class RegistryRoot:
    def __init__(self, root: Path):
        requested = root.expanduser().absolute()
        if requested.exists() or requested.is_symlink():
            _plain_directory(requested)
        else:
            try:
                requested.mkdir(parents=True, mode=0o700)
            except OSError as exc:
                raise RegistryContainmentError(f"cannot create registry root: {requested}") from exc
            _plain_directory(requested)
        try:
            self.path = requested.resolve(strict=True)
        except OSError as exc:
            raise RegistryContainmentError(f"cannot canonicalize registry root: {requested}") from exc
        _plain_directory(self.path)

        self.staging_root = self.path / ".staging"
        self.rollback_root = self.path / ".rollback"
        self.lock_root = self.path / ".locks"
        for managed in (self.staging_root, self.rollback_root, self.lock_root):
            _ensure_plain_directory(managed)

    def contained(self, candidate: Path) -> Path:
        absolute = candidate.absolute()
        try:
            resolved = absolute.resolve(strict=False)
            resolved.relative_to(self.path)
        except (OSError, ValueError) as exc:
            raise RegistryContainmentError(f"registry path escapes its configured root: {candidate}") from exc

        current = self.path
        try:
            relative = absolute.relative_to(self.path)
        except ValueError as exc:
            raise RegistryContainmentError(f"registry path escapes its configured root: {candidate}") from exc
        for component in relative.parts:
            current = current / component
            if current.exists() or current.is_symlink():
                status = current.lstat()
                if stat.S_ISLNK(status.st_mode) or _is_reparse(status):
                    raise RegistryContainmentError(f"registry path contains a link or reparse point: {current}")
        return absolute

    def package_name_root(self, name: str, *, create: bool = False) -> Path:
        identity_probe = PackageIdentity(name, "0")
        path = self.contained(self.path / identity_probe.name)
        if create:
            _ensure_plain_directory(path)
            self.contained(path)
        return path

    def package_path(self, identity: PackageIdentity, *, create_parent: bool = False) -> Path:
        parent = self.package_name_root(identity.name, create=create_parent)
        return self.contained(parent / identity.version)

    def lock(self, identity: PackageIdentity, *, exclusive: bool) -> "PackageLock":
        return PackageLock(self, identity, exclusive=exclusive)

    def transaction(self, identity: PackageIdentity, *, force: bool) -> "PackageTransaction":
        return PackageTransaction(self, identity, force=force)


class PackageLock:
    def __init__(self, registry: RegistryRoot, identity: PackageIdentity, *, exclusive: bool):
        self.registry = registry
        self.identity = identity
        self.exclusive = exclusive
        self.descriptor: int | None = None

    def __enter__(self) -> "PackageLock":
        path = self.registry.contained(self.registry.lock_root / self.identity.lock_name)
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            descriptor = os.open(path, flags, 0o600)
            status = os.fstat(descriptor)
            if not stat.S_ISREG(status.st_mode) or _is_reparse(status):
                raise RegistryContainmentError("registry lock is not a plain regular file")
            if hasattr(os, "fchmod"):
                os.fchmod(descriptor, 0o600)
        except Exception:
            if "descriptor" in locals():
                os.close(descriptor)
            raise
        self.descriptor = descriptor

        deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
        try:
            while True:
                try:
                    self._try_lock()
                    return self
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise RegistryBusyError(
                            f"registry package is busy: {self.identity.source_hint}"
                        )
                    time.sleep(0.05)
        except BaseException as exc:
            try:
                self._close_descriptor()
            except OSError as cleanup_error:
                raise RegistryCleanupError(
                    "failed to close an unacquired package lock"
                ) from cleanup_error
            raise

    def _try_lock(self) -> None:
        if self.descriptor is None:
            raise RegistryTransactionError("registry lock is not open")
        if os.name == "nt":  # pragma: no cover - exercised by Windows release CI
            import msvcrt

            os.lseek(self.descriptor, 0, os.SEEK_SET)
            if os.fstat(self.descriptor).st_size == 0:
                os.write(self.descriptor, b"\0")
                os.fsync(self.descriptor)
                os.lseek(self.descriptor, 0, os.SEEK_SET)
            mode = msvcrt.LK_NBLCK if self.exclusive else msvcrt.LK_NBRLCK
            try:
                msvcrt.locking(self.descriptor, mode, 1)
            except OSError as exc:
                if exc.errno in {errno.EACCES, errno.EDEADLK, errno.EAGAIN}:
                    raise BlockingIOError from exc
                raise
            return

        import fcntl

        mode = fcntl.LOCK_EX if self.exclusive else fcntl.LOCK_SH
        fcntl.flock(self.descriptor, mode | fcntl.LOCK_NB)

    def _unlock(self) -> None:
        if self.descriptor is None:
            raise RegistryTransactionError("registry lock is not open")
        if os.name == "nt":  # pragma: no cover - exercised by Windows release CI
            import msvcrt

            os.lseek(self.descriptor, 0, os.SEEK_SET)
            msvcrt.locking(self.descriptor, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(self.descriptor, fcntl.LOCK_UN)

    def _close_descriptor(self) -> None:
        if self.descriptor is None:
            return
        descriptor = self.descriptor
        self.descriptor = None
        os.close(descriptor)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        unlock_error: OSError | None = None
        close_error: OSError | None = None
        try:
            self._unlock()
        except OSError as caught:
            unlock_error = caught
        try:
            self._close_descriptor()
        except OSError as caught:
            close_error = caught
        if unlock_error is not None or close_error is not None:
            detail = "; ".join(
                str(item) for item in (unlock_error, close_error) if item is not None
            )
            raise RegistryCleanupError(f"registry lock cleanup failed: {detail}") from exc
        return False


@dataclass(frozen=True)
class CommitResult:
    status: Literal["published", "unchanged", "replaced"]
    target: Path


class PackageTransaction:
    def __init__(self, registry: RegistryRoot, identity: PackageIdentity, *, force: bool):
        self.registry = registry
        self.identity = identity
        self.force = force
        self._lock = registry.lock(identity, exclusive=True)
        self.work_root: Path | None = None
        self.payload_root: Path | None = None
        self.archive_path: Path | None = None
        self._committed = False

    def __enter__(self) -> "PackageTransaction":
        self._lock.__enter__()
        try:
            self.work_root = Path(
                tempfile.mkdtemp(
                    prefix="package-",
                    dir=self.registry.staging_root,
                )
            )
            self.work_root = self.registry.contained(self.work_root)
            _plain_directory(self.work_root)
            os.chmod(self.work_root, 0o700)
            self.payload_root = self.work_root / "payload"
            self.payload_root.mkdir(mode=0o700)
            self.archive_path = self.work_root / "package.tar.gz"
            return self
        except BaseException as exc:
            failures: list[BaseException] = []
            if self.work_root is not None and (
                self.work_root.exists() or self.work_root.is_symlink()
            ):
                try:
                    self._remove_owned_tree(self.work_root)
                except BaseException as cleanup_error:
                    failures.append(cleanup_error)
            try:
                self._lock.__exit__(type(exc), exc, exc.__traceback__)
            except BaseException as lock_error:
                failures.append(lock_error)
            if failures:
                detail = "; ".join(str(failure) for failure in failures)
                raise RegistryCleanupError(
                    f"registry transaction initialization cleanup is incomplete: {detail}"
                ) from exc
            raise

    def commit(self, staged_snapshot: TreeSnapshot | None = None) -> CommitResult:
        if self.payload_root is None or self.work_root is None:
            raise RegistryTransactionError("registry transaction is not open")
        if self._committed:
            raise RegistryTransactionError("registry transaction was already committed")
        snapshot = staged_snapshot or snapshot_tree(self.payload_root)
        target = self.registry.package_path(self.identity, create_parent=True)

        target_exists = target.exists() or target.is_symlink()
        if target_exists:
            self.registry.contained(target)
            existing = snapshot_tree(target)
            if existing == snapshot:
                return CommitResult("unchanged", target)
            if not self.force:
                raise RegistryConflictError(
                    f"package version is immutable: {self.identity.source_hint}"
                )

        backup: Path | None = None
        if target_exists:
            backup = self._unique_backup_path()
            try:
                os.rename(target, backup)
            except OSError as exc:
                raise RegistryTransactionError("failed to move existing package into rollback state") from exc

        try:
            os.rename(self.payload_root, target)
            self._committed = True
        except OSError as publish_error:
            if backup is None:
                raise RegistryTransactionError("failed to publish staged package") from publish_error
            try:
                os.rename(backup, target)
            except OSError as rollback_error:
                raise RegistryRollbackError(
                    "package publication failed and the previous package could not be restored"
                ) from rollback_error
            raise RegistryTransactionError(
                "package publication failed; the previous package was restored"
            ) from publish_error

        if backup is not None:
            try:
                self._remove_owned_tree(backup)
            except Exception as exc:
                raise RegistryCleanupError(
                    f"new package is committed but rollback cleanup is incomplete: {backup}"
                ) from exc
        return CommitResult("replaced" if backup is not None else "published", target)

    def _unique_backup_path(self) -> Path:
        for _ in range(128):
            candidate = self.registry.contained(
                self.registry.rollback_root
                / f"package-{secrets.token_hex(24)}"
            )
            if not candidate.exists() and not candidate.is_symlink():
                return candidate
        raise RegistryTransactionError("could not allocate a unique rollback path")

    def _remove_owned_tree(self, path: Path) -> None:
        contained = self.registry.contained(path)
        snapshot_tree(contained, CLEANUP_LIMITS)
        try:
            shutil.rmtree(contained)
        except OSError as exc:
            raise RegistryCleanupError(f"failed to remove transaction-owned tree: {contained}") from exc
        if contained.exists() or contained.is_symlink():
            raise RegistryCleanupError(f"transaction-owned tree remains after cleanup: {contained}")

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        cleanup_error: BaseException | None = None
        if self.work_root is not None and (self.work_root.exists() or self.work_root.is_symlink()):
            try:
                self._remove_owned_tree(self.work_root)
            except BaseException as caught:
                cleanup_error = caught
        lock_error: BaseException | None = None
        try:
            self._lock.__exit__(exc_type, exc, traceback)
        except BaseException as caught:
            lock_error = caught
        if cleanup_error is not None or lock_error is not None:
            details = "; ".join(
                str(item) for item in (cleanup_error, lock_error) if item is not None
            )
            raise RegistryCleanupError(f"registry transaction cleanup is incomplete: {details}") from exc
        return False
