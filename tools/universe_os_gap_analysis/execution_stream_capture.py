"""Incremental digest and bounded-prefix storage for one process stream."""

from __future__ import annotations

import errno
import hashlib
import os
import selectors
import sys
from typing import IO


class _StreamCollector:
    """Hash a complete observed stream while retaining only its bounded prefix."""

    def __init__(self, stream: IO[bytes], limit: int) -> None:
        self.stream = stream
        self.limit = limit
        self.stored = bytearray()
        self.observed_count = 0
        self.digest = hashlib.sha256()
        self.error: BaseException | None = None

    def register(self, selector: selectors.BaseSelector) -> None:
        """Register a nonblocking POSIX pipe for readiness polling."""

        if sys.platform == "win32":
            raise OSError(errno.ENOTSUP, "POSIX pipe selection is unavailable")
        descriptor = self.stream.fileno()
        os.set_blocking(descriptor, False)
        selector.register(descriptor, selectors.EVENT_READ, data=self)

    def close(self) -> None:
        """Preserve any earlier capture failure if closing also fails."""

        try:
            self.stream.close()
        except OSError as error:
            if self.error is None:
                self.error = error
            else:
                self.error.add_note(f"closing the output pipe also failed: {error}")

    def observe(self, chunk: bytes) -> None:
        self.digest.update(chunk)
        self.observed_count += len(chunk)
        remaining = self.limit - len(self.stored)
        if remaining > 0:
            self.stored.extend(chunk[:remaining])

    def snapshot(self) -> tuple[bytes, int, str, BaseException | None]:
        return (
            bytes(self.stored),
            self.observed_count,
            self.digest.hexdigest(),
            self.error,
        )
