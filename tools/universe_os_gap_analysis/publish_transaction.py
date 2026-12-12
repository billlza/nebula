"""Recoverable, serialized publication of one complete artifact directory."""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Callable, Iterator, Protocol, Sequence

from .publication_artifacts import _validated_artifact_names
from .publication_ownership import _is_link_like, ownership_artifact, validate_output_ownership
from .publication_workspace import publication_workspace


class _Artifact(Protocol):
    name: str
    content: bytes


class _PublishRecoveryError(OSError):
    """A publish could not finish recovery; its state remains on disk."""

    def __init__(self, message: str, recovery_path: Path, *, committed: bool) -> None:
        super().__init__(message)
        self.recovery_path = recovery_path
        self.committed = committed


_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[str, tuple[threading.Lock, int]] = {}
_BUILDING_STATE = "building"
_PENDING_STATE = "pending"
_COMMITTED_STATE = "committed"
_HAD_OLD_MARKER = "had-old"
_LOCK_FILE = "publish.lock"
_NEW_DIRECTORY = "new"
_OLD_DIRECTORY = "old"
_OWNER_MARKER = "workspace-v1"


def _atomic_commit(
    output_dir: str | os.PathLike[str],
    artifacts: Sequence[_Artifact],
    *,
    pre_commit_check: Callable[[], None] | None = None,
) -> tuple[str, ...]:
    """Replace a managed output with one complete artifact generation.

    The caller check runs under the publication lock after staging and syncing,
    but before the old output moves. Its exception preserves the old output.
    """

    artifacts = tuple(artifacts)
    requested_destination = Path(output_dir)
    if _is_link_like(requested_destination):
        raise OSError(
            "output directory final component must not be a link or junction: "
            f"{requested_destination}"
        )
    destination = requested_destination.resolve(strict=False)
    workspace = publication_workspace(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and not destination.is_dir():
        raise NotADirectoryError(f"output path is not a directory: {destination}")

    stored_artifacts = (*artifacts, ownership_artifact(destination))
    stored_names = _validated_artifact_names(stored_artifacts)
    artifact_names = stored_names[:-1]
    validate_output_ownership(destination)
    with _publication_lock(destination, workspace):
        validate_output_ownership(destination)
        _recover_transactions(destination, workspace)
        validate_output_ownership(destination)
        transaction = Path(
            tempfile.mkdtemp(
                prefix=_transaction_prefix(_BUILDING_STATE),
                dir=workspace,
            )
        )
        pending_ready = False
        install_started = False
        try:
            had_old = destination.exists()
            if had_old:
                _write_marker(transaction / _HAD_OLD_MARKER)
            _stage_generation(transaction, stored_artifacts)
            pending = transaction.with_name(
                transaction.name.replace(
                    _transaction_prefix(_BUILDING_STATE),
                    _transaction_prefix(_PENDING_STATE),
                    1,
                )
            )
            _replace_and_sync(transaction, pending)
            transaction = pending
            pending_ready = True
            if pre_commit_check is not None:
                pre_commit_check()
            install_started = True
            committed = _install_generation(transaction, destination, had_old)
        except BaseException as error:
            try:
                if transaction.exists():
                    if install_started:
                        _rollback_pending(transaction, destination)
                    elif pending_ready:
                        _remove_transaction(transaction)
                    else:
                        _discard_building(transaction)
            except BaseException as recovery_error:
                raise _PublishRecoveryError(
                    "publish failed and rollback did not complete; "
                    f"recoverable transaction retained at {transaction}: "
                    f"{recovery_error}",
                    transaction,
                    committed=False,
                ) from error
            raise

        try:
            _remove_transaction(committed)
        except OSError as error:
            raise _PublishRecoveryError(
                "publish committed but old-generation cleanup did not complete; "
                f"recoverable transaction retained at {committed}: {error}",
                committed,
                committed=True,
            ) from error

    return tuple(
        sorted(
            str(requested_destination / artifact_name)
            for artifact_name in artifact_names
        )
    )


def _stage_generation(pending: Path, artifacts: Sequence[_Artifact]) -> None:
    generation = pending / _NEW_DIRECTORY
    generation.mkdir()
    for artifact in artifacts:
        path = generation.joinpath(*PurePosixPath(artifact.name).parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(artifact.content)
            output.flush()
            os.fsync(output.fileno())
    for directory, _, _ in os.walk(generation, topdown=False):
        _fsync_directory(Path(directory))
    _fsync_directory(pending)


def _install_generation(pending: Path, destination: Path, had_old: bool) -> Path:
    new = pending / _NEW_DIRECTORY
    old = pending / _OLD_DIRECTORY
    if had_old:
        _replace_and_sync(destination, old)
    _replace_and_sync(new, destination)

    committed = pending.with_name(
        pending.name.replace(
            _transaction_prefix(_PENDING_STATE),
            _transaction_prefix(_COMMITTED_STATE),
            1,
        )
    )
    try:
        _replace_and_sync(pending, committed)
    except BaseException as error:
        if committed.exists() and not pending.exists():
            try:
                _replace_and_sync(committed, pending)
            except BaseException as recovery_error:
                if pending.exists() and not committed.exists():
                    raise error
                raise _PublishRecoveryError(
                    "publish state transition failed and could not be reversed; "
                    f"recoverable transaction retained at {committed}: "
                    f"{recovery_error}",
                    committed,
                    committed=True,
                ) from error
        raise
    return committed


def _rollback_pending(pending: Path, destination: Path) -> None:
    new = pending / _NEW_DIRECTORY
    old = pending / _OLD_DIRECTORY
    had_old = (pending / _HAD_OLD_MARKER).exists()
    if had_old and old.exists():
        if destination.exists():
            if new.exists():
                raise OSError(
                    "ambiguous pending transaction has both old output "
                    "and staged new data"
                )
            _replace_and_sync(destination, new)
        _replace_and_sync(old, destination)
    elif had_old:
        if not destination.exists() or not new.exists():
            raise OSError("pending transaction lost its complete old generation")
    elif not new.exists():
        if not destination.exists():
            raise OSError("pending transaction lost its staged generation")
        _replace_and_sync(destination, new)
    elif destination.exists():
        raise OSError("unexpected output appeared during a pending transaction")
    _remove_transaction(pending)


def _recover_transactions(destination: Path, workspace: Path) -> None:
    for transaction in _matching_transactions(workspace, _BUILDING_STATE):
        try:
            _discard_building(transaction)
        except OSError as error:
            raise _PublishRecoveryError(
                "incomplete staging cleanup failed; "
                f"state retained at {transaction}: {error}",
                transaction,
                committed=False,
            ) from error

    committed = _matching_transactions(workspace, _COMMITTED_STATE)
    for transaction in committed:
        if not destination.is_dir():
            raise _PublishRecoveryError(
                "committed transaction has no installed output; "
                f"manual recovery required at {transaction}",
                transaction,
                committed=True,
            )
        try:
            _remove_transaction(transaction)
        except OSError as error:
            raise _PublishRecoveryError(
                "committed transaction cleanup failed; "
                f"state retained at {transaction}: {error}",
                transaction,
                committed=True,
            ) from error

    pending = _matching_transactions(workspace, _PENDING_STATE)
    if len(pending) > 1:
        raise _PublishRecoveryError(
            "multiple pending transactions require manual recovery: "
            + ", ".join(str(path) for path in pending),
            pending[0],
            committed=False,
        )
    if pending:
        try:
            _rollback_pending(pending[0], destination)
        except OSError as error:
            raise _PublishRecoveryError(
                "pending transaction recovery failed; "
                f"state retained at {pending[0]}: {error}",
                pending[0],
                committed=False,
            ) from error


def _matching_transactions(workspace: Path, state: str) -> tuple[Path, ...]:
    prefix = _transaction_prefix(state)
    matches = tuple(
        sorted(
            path
            for path in workspace.iterdir()
            if path.name.startswith(prefix)
            and path.is_dir()
            and not _is_link_like(path)
        )
    )
    return matches


def _remove_transaction(transaction: Path) -> None:
    for name in (_OLD_DIRECTORY, _NEW_DIRECTORY):
        path = transaction / name
        if path.exists():
            shutil.rmtree(path)
    marker = transaction / _HAD_OLD_MARKER
    if marker.exists():
        marker.unlink()
    transaction.rmdir()
    _fsync_directory(transaction.parent)


def _discard_building(transaction: Path) -> None:
    parent = transaction.parent
    shutil.rmtree(transaction)
    _fsync_directory(parent)


def _write_marker(path: Path) -> None:
    with path.open("xb") as marker:
        marker.write(b"1\n")
        marker.flush()
        os.fsync(marker.fileno())


def _replace_and_sync(source: Path, destination: Path) -> None:
    source_parent = source.parent
    destination_parent = destination.parent
    os.replace(source, destination)
    _fsync_directory(source_parent)
    if destination_parent != source_parent:
        _fsync_directory(destination_parent)


def _fsync_directory(directory: Path) -> None:
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_DIRECTORY", 0)
    descriptor = os.open(directory, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _transaction_prefix(state: str) -> str:
    return f"{state}-"


@contextmanager
def _publication_lock(destination: Path, workspace: Path) -> Iterator[None]:
    _prepare_workspace(workspace)
    key = os.fspath(workspace)
    with _thread_lock(key):
        lock_path = workspace / _LOCK_FILE
        if _is_link_like(lock_path):
            raise OSError(f"publication lock must not be a symbolic link: {lock_path}")
        flags = (
            os.O_RDWR
            | os.O_CREAT
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        descriptor = os.open(lock_path, flags, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise OSError(f"publication lock is not a regular file: {lock_path}")
            _lock_descriptor(descriptor)
            _validate_workspace_entries(workspace)
            yield
        finally:
            os.close(descriptor)


def _prepare_workspace(workspace: Path) -> None:
    workspace.mkdir(mode=0o700, exist_ok=True)
    if _is_link_like(workspace) or not workspace.is_dir():
        raise OSError(f"publication workspace is not a private directory: {workspace}")
    if os.name != "nt":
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


def _validate_workspace_entries(workspace: Path) -> None:
    fixed_names = {_LOCK_FILE, _OWNER_MARKER}
    transaction_prefixes = tuple(
        _transaction_prefix(state)
        for state in (_BUILDING_STATE, _PENDING_STATE, _COMMITTED_STATE)
    )
    for path in workspace.iterdir():
        if path.name in fixed_names:
            continue
        if (
            path.name.startswith(transaction_prefixes)
            and path.is_dir()
            and not _is_link_like(path)
        ):
            continue
        raise OSError(f"unexpected content in publication workspace: {path}")


@contextmanager
def _thread_lock(key: str) -> Iterator[None]:
    with _LOCKS_GUARD:
        lock, users = _LOCKS.get(key, (threading.Lock(), 0))
        _LOCKS[key] = (lock, users + 1)
    acquired = False
    try:
        lock.acquire()
        acquired = True
        yield
    finally:
        if acquired:
            lock.release()
        with _LOCKS_GUARD:
            current_lock, current_users = _LOCKS[key]
            if current_users == 1:
                del _LOCKS[key]
            else:
                _LOCKS[key] = (current_lock, current_users - 1)


def _lock_descriptor(descriptor: int) -> None:
    if os.name == "nt":  # pragma: no cover - exercised by the Windows lane.
        import msvcrt

        if os.fstat(descriptor).st_size == 0:
            os.write(descriptor, b"\0")
            os.fsync(descriptor)
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
        return

    import fcntl

    fcntl.flock(descriptor, fcntl.LOCK_EX)
