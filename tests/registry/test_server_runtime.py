from __future__ import annotations

import contextlib
import json
import select
import socket
import sys
import tempfile
import threading
import time
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

REGISTRY_DIR = Path(__file__).resolve().parents[2] / "tooling" / "registry"
sys.path.insert(0, str(REGISTRY_DIR))

from registry_archive import write_package_archive
from registry_contract import PackageIdentity, RegistryEndpoint
from registry_transaction import RegistryRoot
from server import (
    MAX_LIST_ENTRIES,
    MAX_REQUEST_HEADER_BYTES,
    RegistryHandler,
    RegistryServer,
)


class TrackingRegistryHandler(RegistryHandler):
    authorization_attempted = threading.Event()

    def _authorize(self) -> bool:
        self.authorization_attempted.set()
        return super()._authorize()


@contextlib.contextmanager
def running_registry(
    root: Path,
    *,
    timeout_seconds: float = 2.0,
    token: str | None = "secret",
    handler: type[RegistryHandler] = RegistryHandler,
) -> Iterator[RegistryServer]:
    registry = RegistryRoot(root)
    server = RegistryServer(
        ("127.0.0.1", 0),
        handler,
        registry=registry,
        token=token,
        port_file=None,
        request_timeout_seconds=timeout_seconds,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)
        if thread.is_alive():
            raise RuntimeError("registry server thread did not stop")


def raw_round_trip(port: int, payload: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=2.0) as connection:
        connection.settimeout(2.0)
        connection.sendall(payload)
        connection.shutdown(socket.SHUT_WR)
        response = bytearray()
        while True:
            chunk = connection.recv(65536)
            if not chunk:
                return bytes(response)
            response.extend(chunk)


def write_package(root: Path, identity: PackageIdentity) -> None:
    (root / "src").mkdir(parents=True)
    (root / "src" / "lib.nb").write_text("module lib\n", encoding="utf-8")
    (root / "nebula.toml").write_text(
        "schema_version = 1\n[package]\n"
        f'name = "{identity.name}"\nversion = "{identity.version}"\n'
        'entry = "src/lib.nb"\nsrc_dir = "src"\n',
        encoding="utf-8",
    )
    (root / "nebula-package.toml").write_text(
        "schema_version = 1\n"
        f'name = "{identity.name}"\nversion = "{identity.version}"\n'
        f'source_kind = "registry"\nsource_hint = "{identity.source_hint}"\n',
        encoding="utf-8",
    )


class RegistryStartupTests(unittest.TestCase):
    def test_loopback_startup_does_not_require_reverse_dns(self) -> None:
        directory = self.enterContext(tempfile.TemporaryDirectory())
        with mock.patch.object(
            socket, "gethostbyaddr", side_effect=AssertionError("unexpected reverse lookup")
        ):
            server = self.enterContext(running_registry(Path(directory) / "registry"))

        host, port = server.socket.getsockname()[:2]
        self.assertEqual((server.server_name, server.server_port), (host, port))
        self.assertEqual(host, "127.0.0.1")
        self.assertGreater(port, 0)
        response = raw_round_trip(
            port, b"GET /healthz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
        )
        headers, body = response.split(b"\r\n\r\n", 1)
        self.assertIn(b" 200 ", headers.split(b"\r\n", 1)[0])
        self.assertEqual(json.loads(body), {"status": "ok"})

    def test_failed_port_publication_closes_bound_socket(self) -> None:
        listeners: list[socket.socket] = []

        class ObservedServer(RegistryServer):
            def server_bind(self) -> None:
                super().server_bind()
                listeners.append(self.socket)

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            target = base / "server.port"
            target.mkdir()
            try:
                with self.assertRaises(OSError), ObservedServer(
                    ("127.0.0.1", 0),
                    RegistryHandler,
                    registry=RegistryRoot(base / "registry"),
                    token=None,
                    port_file=target,
                    request_timeout_seconds=2.0,
                ):
                    self.fail("a directory cannot be replaced by a port record")
                self.assertEqual(len(listeners), 1)
                self.assertEqual(listeners[0].fileno(), -1)
                self.assertTrue(target.is_dir())
                self.assertFalse(list(base.glob(".server.port.*")))
            finally:
                for listener in listeners:
                    listener.close()


class RequestHeaderBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        TrackingRegistryHandler.authorization_attempted.clear()

    def test_aggregate_header_limit_rejects_before_authorization_and_closes(self) -> None:
        header_fields = [b"Host: localhost\r\n", b"Authorization: Bearer secret\r\n"]
        header_fields.extend(
            f"X-Fill-{index}: ".encode("ascii") + b"a" * 900 + b"\r\n"
            for index in range(80)
        )
        self.assertGreater(sum(map(len, header_fields)) + 2, MAX_REQUEST_HEADER_BYTES)

        with (
            tempfile.TemporaryDirectory() as directory,
            running_registry(Path(directory), handler=TrackingRegistryHandler) as server,
        ):
            response = raw_round_trip(
                server.server_port,
                b"GET /v1/packages HTTP/1.1\r\n"
                + b"".join(header_fields)
                + b"\r\n",
            )

        self.assertIn(b" 431 ", response.split(b"\r\n", 1)[0])
        self.assertIn(b"Connection: close\r\n", response)
        self.assertFalse(TrackingRegistryHandler.authorization_attempted.is_set())

    def test_continuous_slow_drip_cannot_extend_absolute_header_deadline(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            running_registry(
                Path(directory),
                timeout_seconds=0.20,
                handler=TrackingRegistryHandler,
            ) as server,
        ):
            started = time.monotonic()
            with socket.create_connection(
                ("127.0.0.1", server.server_port), timeout=2.0
            ) as connection:
                connection.settimeout(2.0)
                connection.sendall(
                    b"GET /v1/packages HTTP/1.1\r\nHost: localhost\r\nX-Slow: "
                )
                for _ in range(12):
                    # Read the timeout response as soon as it arrives. A
                    # further write to a closing peer can discard the 408.
                    ready, _, _ = select.select([connection], [], [], 0.04)
                    if ready:
                        break
                    try:
                        connection.sendall(b"a")
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        break
                response = bytearray()
                while True:
                    try:
                        chunk = connection.recv(65536)
                    except (ConnectionResetError, ConnectionAbortedError):
                        break
                    if not chunk:
                        break
                    response.extend(chunk)
            elapsed = time.monotonic() - started

        self.assertLess(elapsed, 1.0)
        self.assertIn(b" 408 ", bytes(response).split(b"\r\n", 1)[0])
        self.assertIn(b"Connection: close\r\n", response)
        self.assertFalse(TrackingRegistryHandler.authorization_attempted.is_set())

    def test_put_body_bytes_preread_with_headers_are_preserved(self) -> None:
        identity = PackageIdentity("preread_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "package"
            write_package(package, identity)
            archive_path = root / "package.tar.gz"
            with archive_path.open("wb") as output:
                write_package_archive(package, output)
            archive = archive_path.read_bytes()

            with running_registry(root / "registry") as server:
                endpoint = RegistryEndpoint.parse(f"http://127.0.0.1:{server.server_port}")
                path = endpoint.archive(identity).split(endpoint.base_url, 1)[1]
                response = raw_round_trip(
                    server.server_port,
                    f"PUT {path} HTTP/1.1\r\n".encode("ascii")
                    + b"Host: localhost\r\n"
                    + b"Authorization: Bearer secret\r\n"
                    + b"Content-Type: application/gzip\r\n"
                    + f"Content-Length: {len(archive)}\r\n".encode("ascii")
                    + b"Connection: close\r\n\r\n"
                    + archive,
                )
                committed = server.registry.package_path(identity)
                self.assertTrue((committed / "nebula.toml").is_file())

        self.assertIn(b" 201 ", response.split(b"\r\n", 1)[0])


class ListingBudgetIntegrationTests(unittest.TestCase):
    def test_listing_budget_applies_to_the_real_global_directory_walk(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory))
            managed_entry_count = sum(1 for _ in registry.path.iterdir())
            package_count = MAX_LIST_ENTRIES // 2
            for index in range(package_count):
                (registry.path / f"p{index:04d}").mkdir()
            nested_count = MAX_LIST_ENTRIES - managed_entry_count - package_count + 1
            for index in range(nested_count):
                (registry.path / "p0000" / f"{index:04d}").mkdir()
            server = RegistryServer(
                ("127.0.0.1", 0),
                RegistryHandler,
                registry=registry,
                token=None,
                port_file=None,
                request_timeout_seconds=2.0,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                response = raw_round_trip(
                    server.server_port,
                    b"GET /v1/packages HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n",
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5.0)

        self.assertIn(b" 413 ", response.split(b"\r\n", 1)[0])
        self.assertIn(b"registry listing exceeds the 10000-entry limit", response)


if __name__ == "__main__":
    unittest.main()
