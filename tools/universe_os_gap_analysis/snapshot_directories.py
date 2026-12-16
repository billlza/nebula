"""Descriptor operations for bounded file reads and ordered directory walks."""

from __future__ import annotations

import os
from collections.abc import Iterator, Sequence
from contextlib import ExitStack
from dataclasses import dataclass

_FLAGS = (
    os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
)
# Reuse up to eight ancestors. Deeper paths keep only the final tail handle.
_MAX_PREFIX = 8
_READ_CHUNK_BYTES = 256 * 1024


def read_snapshot_chunks(descriptor: int, size: int) -> Iterator[bytes]:
    """Read at most one byte beyond the opening size of a regular file.

    Callers must check the observed length and file identity before accepting
    the data. The extra byte lets them detect growth without chasing a writer.
    """
    remaining = size + 1
    while remaining > 0:
        requested = min(remaining, _READ_CHUNK_BYTES)
        chunk = os.read(descriptor, requested)
        if not chunk:
            return
        yield chunk
        remaining -= len(chunk)
        # A partial read may still leave data. Stop only if the request
        # included the extra byte and we received exactly the expected data.
        if remaining == 1 and len(chunk) < requested:
            return


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
        info.st_size, info.st_mtime_ns, info.st_ctime_ns,
    )


@dataclass(frozen=True, slots=True)
class _Directory:
    name: str | bytes
    descriptor: int
    identity: tuple[int, ...]


class SnapshotDirectories:
    """Reuse only the common directory prefix of consecutive paths."""

    def __init__(self, root: int) -> None:
        self._root = root
        self._prefix: list[_Directory] = []
        self._tail: int | None = None

    def _release(self, keep: int) -> None:
        if keep < len(self._prefix):
            with ExitStack() as stack:
                for entry in self._prefix[keep:]:
                    stack.callback(os.close, entry.descriptor)
                del self._prefix[keep:]

    def _close_tail(self) -> None:
        if self._tail is not None:
            previous, self._tail = self._tail, None
            os.close(previous)

    def close(self) -> None:
        try:
            self._close_tail()
        finally:
            self._release(0)

    def parent(self, components: Sequence[str | bytes]) -> int:
        """Borrow the parent descriptor until the next call or the end of this snapshot."""
        self._close_tail()
        parent = self._root
        shared = 0
        for entry, name in zip(self._prefix, components):
            if entry.name != name:
                break
            live = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if _identity(live) != entry.identity:
                break
            parent = entry.descriptor
            shared += 1
        self._release(shared)
        for name in components[shared:_MAX_PREFIX]:
            with ExitStack() as pending:
                child = os.open(name, _FLAGS, dir_fd=parent)
                pending.callback(os.close, child)
                self._prefix.append(_Directory(name, child, _identity(os.fstat(child))))
                pending.pop_all()  # The prefix now owns the descriptor.
                parent = child
        for name in components[_MAX_PREFIX:]:
            previous = self._tail
            self._tail = os.open(name, _FLAGS, dir_fd=parent)
            parent = self._tail
            if previous is not None:
                os.close(previous)
        return parent
