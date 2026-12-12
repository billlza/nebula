"""Incremental digest and bounded-prefix storage for one process stream."""

from __future__ import annotations

import hashlib
from typing import BinaryIO


class _StreamCollector:
    """Hash a complete observed stream while retaining only its bounded prefix."""

    def __init__(self, stream: BinaryIO, limit: int) -> None:
        self.stream = stream
        self.limit = limit
        self.stored = bytearray()
        self.observed_count = 0
        self.digest = hashlib.sha256()
        self.error: BaseException | None = None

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
