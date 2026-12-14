from __future__ import annotations

import os
import socket
import socketserver
import tempfile
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, BinaryIO

from registry_transaction import (
    RegistryCleanupError,
    RegistryContainmentError,
    RegistryRoot,
)

MAX_CONCURRENT_REQUESTS = 64
MAX_REQUEST_HEADER_BYTES = 64 * 1024


class RequestHeaderLimitError(Exception):
    """The complete HTTP field section exceeded its public byte budget."""


class RequestHeaderDeadlineError(TimeoutError):
    """The absolute HTTP request-line/header deadline expired."""


class DeadlineRequestReader:
    """Bound header parsing without discarding bytes already read from the socket.

    ``BufferedReader.readline`` may perform multiple socket reads under one idle timeout.  Reading
    one raw-buffer chunk at a time lets us recompute an absolute deadline after every arrival.  Any
    bytes after the terminating empty header line remain in ``_pending`` and are returned to the
    request body reader before touching the socket again.
    """

    def __init__(self, source: BinaryIO, connection: socket.socket, timeout_seconds: float):
        self._source = source
        self._connection = connection
        self._timeout_seconds = timeout_seconds
        self._pending = bytearray()
        self._deadline: float | None = None
        self._count_header_fields = False
        self._header_bytes = 0

    def begin_request_headers(self) -> None:
        if self._deadline is not None:
            raise RuntimeError("request header parsing is already active")
        self._deadline = time.monotonic() + self._timeout_seconds
        self._count_header_fields = False
        self._header_bytes = 0

    def begin_header_fields(self) -> None:
        if self._deadline is None:
            raise RuntimeError("request header parsing is not active")
        self._count_header_fields = True

    def finish_request_headers(self) -> None:
        self._deadline = None
        self._count_header_fields = False
        self._connection.settimeout(self._timeout_seconds)

    def readline(self, size: int = -1) -> bytes:
        if self._deadline is None:
            return self._read_pending_line(size)
        maximum = size if size >= 0 else MAX_REQUEST_HEADER_BYTES + 1
        while True:
            self._remaining_seconds()
            newline = self._pending.find(b"\n", 0, maximum)
            if newline >= 0:
                return self._take_header_bytes(newline + 1)
            if len(self._pending) >= maximum:
                return self._take_header_bytes(maximum)
            if (
                self._count_header_fields
                and self._header_bytes + len(self._pending) > MAX_REQUEST_HEADER_BYTES
            ):
                raise RequestHeaderLimitError
            read_size = min(8192, maximum - len(self._pending))
            chunk = self._read_one_chunk(read_size)
            if not chunk:
                return self._take_header_bytes(len(self._pending))
            self._pending.extend(chunk)

    def read(self, size: int = -1) -> bytes:
        if size == 0:
            return b""
        if size < 0:
            prefix = bytes(self._pending)
            self._pending.clear()
            return prefix + self._source.read()
        prefix_size = min(size, len(self._pending))
        prefix = bytes(self._pending[:prefix_size])
        del self._pending[:prefix_size]
        if prefix_size == size:
            return prefix
        return prefix + self._source.read(size - prefix_size)

    def close(self) -> None:
        self._source.close()

    @property
    def closed(self) -> bool:
        return self._source.closed

    def _read_pending_line(self, size: int) -> bytes:
        if not self._pending:
            return self._source.readline(size)
        maximum = len(self._pending) if size < 0 else min(size, len(self._pending))
        newline = self._pending.find(b"\n", 0, maximum)
        take = newline + 1 if newline >= 0 else maximum
        if take == 0 and size != 0:
            return self._source.readline(size)
        prefix = bytes(self._pending[:take])
        del self._pending[:take]
        if newline >= 0 or (size >= 0 and len(prefix) == size):
            return prefix
        return prefix + self._source.readline(-1 if size < 0 else size - len(prefix))

    def _take_header_bytes(self, count: int) -> bytes:
        if self._count_header_fields and self._header_bytes + count > MAX_REQUEST_HEADER_BYTES:
            raise RequestHeaderLimitError
        result = bytes(self._pending[:count])
        del self._pending[:count]
        if self._count_header_fields:
            self._header_bytes += count
        return result

    def _read_one_chunk(self, maximum: int) -> bytes:
        remaining = self._remaining_seconds()
        self._connection.settimeout(remaining)
        try:
            read1 = getattr(self._source, "read1", None)
            return self._source.read(maximum) if read1 is None else read1(maximum)
        except (socket.timeout, TimeoutError) as exc:
            raise RequestHeaderDeadlineError from exc

    def _remaining_seconds(self) -> float:
        if self._deadline is None:
            raise RuntimeError("request header parsing is not active")
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise RequestHeaderDeadlineError
        return remaining


class RequestHeaderGuardMixin:
    """Integrate the bounded reader with ``BaseHTTPRequestHandler``'s parser."""

    rfile: DeadlineRequestReader
    server: Any

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(self.server.request_timeout_seconds)
        self.rfile = DeadlineRequestReader(
            self.rfile,
            self.connection,
            self.server.request_timeout_seconds,
        )

    def handle_one_request(self) -> None:
        self.rfile.begin_request_headers()
        try:
            self.raw_requestline = self.rfile.readline(65537)
            if len(self.raw_requestline) > 65536:
                self.requestline = ""
                self.request_version = ""
                self.command = ""
                self.rfile.finish_request_headers()
                self.send_error(HTTPStatus.REQUEST_URI_TOO_LONG)
                return
            if not self.raw_requestline:
                self.rfile.finish_request_headers()
                self.close_connection = True
                return
            self.rfile.begin_header_fields()
            parsed = self.parse_request()
            self.rfile.finish_request_headers()
            if not parsed:
                return
            method_name = "do_" + self.command
            if not hasattr(self, method_name):
                self.send_error(
                    HTTPStatus.NOT_IMPLEMENTED,
                    "Unsupported method (%r)" % self.command,
                )
                return
            getattr(self, method_name)()
            self.wfile.flush()
        except RequestHeaderLimitError:
            self._reject_incomplete_headers(
                HTTPStatus.REQUEST_HEADER_FIELDS_TOO_LARGE,
                "request headers exceed the 65536-byte limit",
            )
        except RequestHeaderDeadlineError:
            self._reject_incomplete_headers(
                HTTPStatus.REQUEST_TIMEOUT,
                "request header parsing deadline expired",
            )
        except TimeoutError as exc:
            self.rfile.finish_request_headers()
            self.log_error("Request timed out: %r", exc)
            self.close_connection = True

    def _reject_incomplete_headers(self, status: HTTPStatus, detail: str) -> None:
        self.rfile.finish_request_headers()
        self.close_connection = True
        if not hasattr(self, "requestline"):
            self.requestline = ""
        if not hasattr(self, "request_version"):
            self.request_version = ""
        if not hasattr(self, "command"):
            self.command = ""
        self.send_error(status, detail)


class RegistryServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        registry: RegistryRoot,
        token: str | None,
        port_file: Path | None,
        request_timeout_seconds: float,
    ):
        self.registry = registry
        self.token = token
        self.port_file = port_file
        self.request_timeout_seconds = request_timeout_seconds
        self._request_slots = threading.BoundedSemaphore(MAX_CONCURRENT_REQUESTS)
        super().__init__(server_address, handler_cls)

    def server_bind(self) -> None:
        # HTTPServer resolves even numeric loopback addresses in reverse before
        # listening. The registry needs only the address and port assigned by bind.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def server_activate(self) -> None:
        # Keep port publication inside TCPServer's bind/activate transaction.
        # If it fails, the constructor closes the listening socket immediately.
        super().server_activate()
        self._write_port_file()

    def _write_port_file(self) -> None:
        if self.port_file is None:
            return
        self.port_file.parent.mkdir(parents=True, exist_ok=True)
        if self.port_file.is_symlink():
            raise RegistryContainmentError("port-file destination must not be a symbolic link")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{self.port_file.name}.", dir=self.port_file.parent
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", closefd=True) as output:
                output.write(str(self.server_port))
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, self.port_file)
        except Exception:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as cleanup_error:
                raise RegistryCleanupError(
                    f"port-file update failed and temporary cleanup was incomplete: {temporary}"
                ) from cleanup_error
            raise

    def process_request(self, incoming, client_address) -> None:
        if not self._request_slots.acquire(blocking=False):
            try:
                incoming.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\n"
                    b"Content-Type: application/json\r\n"
                    b"Content-Length: 26\r\n"
                    b"Connection: close\r\n\r\n"
                    b'{"error":"server is busy"}'
                )
            finally:
                self.shutdown_request(incoming)
            return
        try:
            super().process_request(incoming, client_address)
        except Exception:
            self._request_slots.release()
            raise

    def process_request_thread(self, incoming, client_address) -> None:
        try:
            super().process_request_thread(incoming, client_address)
        finally:
            self._request_slots.release()
