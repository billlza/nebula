"""Recoverable, serialized publication of one complete artifact directory."""

from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from .artifact_profile import SizedArtifact
from .publication_artifacts import _validated_artifact_names
from .publication_ownership import (
    _is_link_like,
    ownership_artifact,
    validate_output_ownership,
)
from .publication_workspace import (
    _OWNER_MARKER,
    _fsync_directory,
    generation_present,
    prepare_workspace,
    publication_workspace,
    transaction_marker_present,
    write_transaction_marker,
)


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
_FIRST_INSTALL_MARKER = "first-install"
_LOCK_FILE = "publish.lock"
_NEW_DIRECTORY = "new"
_OLD_DIRECTORY = "old"


def _atomic_commit(
    output_dir: str | os.PathLike[str],
    artifacts: Sequence[SizedArtifact],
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

    stored_artifacts: tuple[SizedArtifact, ...] = (
        *artifacts,
        ownership_artifact(destination),
    )
    stored_names = _validated_artifact_names(stored_artifacts)
    artifact_names = stored_names[:-1]
    validate_output_ownership(destination)
    with _publication_lock(workspace):
        validate_output_ownership(destination)
        _recover_transactions(destination, workspace)
        validate_output_ownership(destination)
        building = Path(
            tempfile.mkdtemp(
                prefix=_transaction_prefix(_BUILDING_STATE),
                dir=workspace,
            )
        )
        pending = _with_state(building, _PENDING_STATE)
        install_started = False
        try:
            had_old = generation_present(destination)
            marker = _HAD_OLD_MARKER if had_old else _FIRST_INSTALL_MARKER
            write_transaction_marker(building / marker)
            _stage_generation(building, stored_artifacts)
            _replace_and_sync(building, pending)
            if pre_commit_check is not None:
                pre_commit_check()
            install_started = True
            committed = _install_generation(pending, destination, had_old)
        except BaseException as error:
            try:
                # A directory sync can fail after the rename already took effect.
                if generation_present(building):
                    _discard_building(building)
                elif generation_present(pending):
                    if install_started:
                        _rollback_pending(pending, destination)
                    else:
                        _discard_pending(pending)
            except OSError as recovery_error:
                raise _recovery_failure(pending, recovery_error) from error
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


def _stage_generation(pending: Path, artifacts: Sequence[SizedArtifact]) -> None:
    generation = pending / _NEW_DIRECTORY
    generation.mkdir()
    # Track parents before children so every directory is synced bottom-up.
    # A failed directory scan must never silently omit part of a generation.
    directories = {generation: None}
    for artifact in artifacts:
        *parents, name = PurePosixPath(artifact.name).parts
        directory = generation
        for part in parents:
            directory = directory / part
            if directory not in directories:
                directory.mkdir(exist_ok=True)
                directories[directory] = None
        path = directory / name
        with path.open("xb") as output:
            if output.write(artifact.content) != len(artifact.content):
                raise OSError(f"incomplete artifact write: {path}")
            output.flush()
            os.fsync(output.fileno())
    for directory in reversed(directories):
        _fsync_directory(directory)
    _fsync_directory(pending)


def _install_generation(pending: Path, destination: Path, had_old: bool) -> Path:
    new = pending / _NEW_DIRECTORY
    old = pending / _OLD_DIRECTORY
    if had_old:
        _replace_and_sync(destination, old)
    _replace_and_sync(new, destination)

    committed = _with_state(pending, _COMMITTED_STATE)
    try:
        _replace_and_sync(pending, committed)
    except BaseException as error:
        if generation_present(committed) and not generation_present(pending):
            try:
                _replace_and_sync(committed, pending)
            except OSError as recovery_error:
                if generation_present(pending) and not generation_present(committed):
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


def _transaction_prefix(state: str) -> str:
    return f"{state}-"


def _with_state(transaction: Path, state: str) -> Path:
    _, _, suffix = transaction.name.partition("-")
    return transaction.with_name(_transaction_prefix(state) + suffix)


def _recovery_failure(pending: Path, error: OSError) -> _PublishRecoveryError:
    building = _with_state(pending, _BUILDING_STATE)
    path = building if building.is_dir() else pending
    if not path.is_dir():
        path = pending.parent
    return _PublishRecoveryError(
        f"publish rollback or cleanup failed; check transaction state at {path}: {error}",
        path,
        committed=False,
    )


def _check_pending_contents(pending: Path) -> None:
    known = {_HAD_OLD_MARKER, _FIRST_INSTALL_MARKER, _OLD_DIRECTORY, _NEW_DIRECTORY}
    for entry in pending.iterdir():
        if entry.name not in known:
            raise OSError(f"unexpected content in pending transaction: {entry}")


def _discard_pending(pending: Path) -> None:
    # Only discard after the destination has been restored or was never moved.
    # An interruption while deleting markers must leave a disposable directory,
    # never a journal that can replay another rollback against the destination.
    _check_pending_contents(pending)
    if generation_present(pending / _OLD_DIRECTORY):
        raise OSError("pending transaction still contains the previous generation")
    building = _with_state(pending, _BUILDING_STATE)
    _replace_and_sync(pending, building)
    _discard_building(building)


def _rollback_pending(pending: Path, destination: Path) -> None:
    _check_pending_contents(pending)
    new = pending / _NEW_DIRECTORY
    old = pending / _OLD_DIRECTORY
    had_old = transaction_marker_present(pending / _HAD_OLD_MARKER)
    first_install = transaction_marker_present(pending / _FIRST_INSTALL_MARKER)
    old_present = generation_present(old)
    new_present = generation_present(new)
    installed = generation_present(destination)
    if (had_old and first_install) or (old_present and not had_old):
        raise OSError("inconsistent pending transaction markers")
    if had_old and old_present:
        if installed:
            if new_present:
                raise OSError(
                    "ambiguous pending transaction has both old output "
                    "and staged new data"
                )
            _replace_and_sync(destination, new)
        _replace_and_sync(old, destination)
    elif had_old:
        if not installed or not new_present:
            raise OSError("pending transaction lost its complete old generation")
    elif not new_present:
        # An empty legacy journal could also be a partially cleaned rollback.
        # It cannot establish that the installed generation belongs to it.
        if not first_install:
            raise OSError("ambiguous pending transaction requires manual recovery")
        if not installed:
            raise OSError("pending transaction lost its staged generation")
        _replace_and_sync(destination, new)
    elif installed:
        raise OSError("unexpected output appeared during a pending transaction")
    _discard_pending(pending)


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
            raise _recovery_failure(pending[0], error) from error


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
    for name in (_HAD_OLD_MARKER, _FIRST_INSTALL_MARKER):
        (transaction / name).unlink(missing_ok=True)
    transaction.rmdir()
    _fsync_directory(transaction.parent)


def _discard_building(transaction: Path) -> None:
    parent = transaction.parent
    shutil.rmtree(transaction)
    _fsync_directory(parent)


def _replace_and_sync(source: Path, destination: Path) -> None:
    source_parent = source.parent
    destination_parent = destination.parent
    os.replace(source, destination)
    _fsync_directory(source_parent)
    if destination_parent != source_parent:
        _fsync_directory(destination_parent)


@contextmanager
def _publication_lock(workspace: Path) -> Iterator[None]:
    prepare_workspace(workspace)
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
    if sys.platform == "win32":  # pragma: no cover - exercised by the Windows lane.
        import msvcrt

        if os.fstat(descriptor).st_size == 0:
            os.write(descriptor, b"\0")
            os.fsync(descriptor)
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
        return

    import fcntl

    fcntl.flock(descriptor, fcntl.LOCK_EX)
