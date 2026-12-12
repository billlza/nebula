from __future__ import annotations

import contextlib
import os
import sys
import threading
import unittest
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import error, request


REGISTRY_DIR = Path(__file__).resolve().parents[2] / "tooling" / "registry"
sys.path.insert(0, str(REGISTRY_DIR))

from registry_contract import registry_headers, registry_opener
from registry_resources import read_json_response


class TargetHandler(BaseHTTPRequestHandler):
    authorization: str | None = None

    def do_GET(self) -> None:
        type(self).authorization = self.headers.get("Authorization")
        body = b'{"packages":[]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


class CapturingProxyHandler(BaseHTTPRequestHandler):
    contacted = threading.Event()
    authorization: str | None = None

    def do_GET(self) -> None:
        self._reject()

    def do_CONNECT(self) -> None:
        self._reject()

    def _reject(self) -> None:
        type(self).contacted.set()
        type(self).authorization = self.headers.get("Authorization")
        self.send_response(502)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


@contextlib.contextmanager
def running_http_server(
    handler: type[BaseHTTPRequestHandler],
) -> Iterator[ThreadingHTTPServer]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)
        if thread.is_alive():
            raise RuntimeError("HTTP fixture thread did not stop")


class RegistryProxyPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        TargetHandler.authorization = None
        CapturingProxyHandler.authorization = None
        CapturingProxyHandler.contacted.clear()

    def proxy_environment(self, port: int) -> dict[str, str]:
        proxy = f"http://127.0.0.1:{port}"
        return {
            "http_proxy": proxy,
            "HTTP_PROXY": proxy,
            "https_proxy": proxy,
            "HTTPS_PROXY": proxy,
            "all_proxy": "",
            "ALL_PROXY": "",
            "no_proxy": "",
            "NO_PROXY": "",
        }

    def test_loopback_http_is_direct_and_authorization_never_reaches_proxy(self) -> None:
        with (
            running_http_server(TargetHandler) as target,
            running_http_server(CapturingProxyHandler) as proxy,
            mock.patch.dict(os.environ, self.proxy_environment(proxy.server_port), clear=False),
        ):
            url = f"http://127.0.0.1:{target.server_port}/v1/packages"
            req = request.Request(url, headers=registry_headers("secret"), method="GET")
            with registry_opener().open(req, timeout=2.0) as response:
                self.assertEqual(read_json_response(response), {"packages": []})

        self.assertEqual(TargetHandler.authorization, "Bearer secret")
        self.assertFalse(CapturingProxyHandler.contacted.is_set())
        self.assertIsNone(CapturingProxyHandler.authorization)

    def test_remote_https_continues_to_use_configured_proxy(self) -> None:
        with (
            running_http_server(CapturingProxyHandler) as proxy,
            mock.patch.dict(os.environ, self.proxy_environment(proxy.server_port), clear=False),
        ):
            req = request.Request("https://registry.invalid/v1/packages", method="GET")
            with self.assertRaises(error.URLError):
                registry_opener().open(req, timeout=2.0)

        self.assertTrue(CapturingProxyHandler.contacted.is_set())


if __name__ == "__main__":
    unittest.main()
