"""Bounded output retained independently of OS pipe and process lifetimes."""

from __future__ import annotations

import threading


class OutputWindow:
    """Keep an immutable prefix and the latest bytes in a bounded ring."""

    def __init__(self, max_captured_bytes: int):
        if type(max_captured_bytes) is not int or max_captured_bytes < 1:
            raise ValueError("max_captured_bytes must be >= 1")
        self._head_limit = (max_captured_bytes + 1) // 2
        self._tail_limit = max_captured_bytes - self._head_limit
        self._head = bytearray()
        self._tail = bytearray()
        self._ring: memoryview | None = None
        self._tail_next = 0
        self._total_bytes = 0
        self._lock = threading.Lock()

    def _retain(self, chunk: bytes) -> None:
        with self._lock:
            self._total_bytes += len(chunk)
            if self._total_bytes <= self._head_limit:
                self._head.extend(chunk)
                return
            limit = self._tail_limit
            ring = self._ring
            if ring is None:
                remaining = self._head_limit - len(self._head)
                if remaining:
                    self._head.extend(chunk[:remaining])
                    chunk = chunk[remaining:]
                if not limit:
                    return
                # Grow only as data arrives. At overflow, pin the storage and
                # overwrite the oldest bytes without compacting the entire tail.
                space = limit - len(self._tail)
                if len(chunk) <= space:
                    self._tail.extend(chunk)
                    return
                if len(chunk) >= limit:
                    self._tail = bytearray(chunk[-limit:])
                    self._ring = memoryview(self._tail)
                    return
                self._tail.extend(chunk[:space])
                chunk = chunk[space:]
                ring = self._ring = memoryview(self._tail)

            if len(chunk) >= limit:
                ring[:] = chunk[-limit:]
                self._tail_next = 0
                return
            start = self._tail_next
            end = start + len(chunk)
            if end <= limit:
                ring[start:end] = chunk
            else:
                split = limit - start
                ring[start:] = chunk[:split]
                ring[: end - limit] = chunk[split:]
            self._tail_next = end % limit

    @property
    def total_bytes(self) -> int:
        with self._lock:
            return self._total_bytes

    @property
    def retained_bytes(self) -> int:
        with self._lock:
            return len(self._head) + len(self._tail)

    def snapshot(self) -> str:
        with self._lock:
            head = bytes(self._head)
            cursor = self._tail_next
            tail = (
                b"".join((self._ring[cursor:], self._ring[:cursor]))
                if cursor and self._ring is not None
                else bytes(self._tail)
            )
            total_bytes = self._total_bytes
        retained_bytes = len(head) + len(tail)
        if total_bytes == retained_bytes:
            return (head + tail).decode("utf-8", errors="replace")
        omitted_bytes = total_bytes - retained_bytes
        return (
            head.decode("utf-8", errors="replace")
            + "\n[nebula-output-truncated] omitted "
            + f"{omitted_bytes} of {total_bytes} bytes\n"
            + tail.decode("utf-8", errors="replace")
        )
