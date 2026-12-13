"""The release verifier must own its scratch directory and its child service."""

from __future__ import annotations

import io
import os
import shutil
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from scripts.verify_release_control_plane_standard import (
    terminate_process,
    verification_root,
    wait_until_health_ok,
    wait_until_ready_ok,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
try:
    from release_control_plane_workspace import _rewrite_path_dependencies
    from service_probe import start_process, wait_for_listener_bound
finally:
    sys.path.pop(0)


class PublishableWorkspaceTests(unittest.TestCase):
    def test_reusing_parent_never_replaces_existing_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as parent, redirect_stderr(io.StringIO()):
            saved = Path(parent) / "release_control_plane_workspace" / "saved"
            saved.parent.mkdir()
            saved.write_bytes(b"retained")
            with verification_root(parent, keep=False) as first:
                (first / "log").write_bytes(b"first")
            with verification_root(parent, keep=False) as second:
                self.assertNotEqual(first, second)
                self.assertFalse(any(second.iterdir()))
            self.assertEqual((first / "log").read_bytes(), b"first")
            self.assertEqual(saved.read_bytes(), b"retained")

    def test_default_cleanup_and_explicit_retention_on_failure(self) -> None:
        for keep in (False, True):
            with self.subTest(keep=keep), redirect_stderr(io.StringIO()):
                with (
                    self.assertRaisesRegex(RuntimeError, "probe failure"),
                    verification_root("", keep=keep) as root,
                ):
                    (root / "state").mkdir()
                    raise RuntimeError("probe failure")
                if keep:
                    self.addCleanup(shutil.rmtree, root)
                self.assertEqual(root.exists(), keep)

    def test_toml_dependency_path_keeps_unicode_scalars(self) -> None:
        with tempfile.TemporaryDirectory() as parent:
            root = Path(parent) / "示例 🪐"
            package = root / "official" / "nebula-config"
            package.mkdir(parents=True)
            manifest = root / "nebula.toml"
            manifest.write_text(
                '[dependencies]\napp_config = { path = "../../../../official/nebula-config" }\n',
                encoding="utf-8",
            )
            _rewrite_path_dependencies(manifest, root, {"app_config": package.name})
            parsed = tomllib.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(
                parsed["dependencies"]["app_config"]["path"], str(package.resolve())
            )

    def test_health_does_not_replace_readiness_and_pipes_are_reaped(self) -> None:
        program = """
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}' if self.path == '/healthz' else b'[]')

with HTTPServer(('127.0.0.1', 0), Handler) as server:
    print(json.dumps(dict(event='listener_bound', port=server.server_port)), file=sys.stderr, flush=True)
    server.serve_forever()
"""
        proc, output = start_process(
            [sys.executable, "-I", "-c", program],
            "listener_bound",
            env=os.environ.copy(),
        )
        try:
            _, port = wait_for_listener_bound(proc, output)
            wait_until_health_ok(proc, output, port)
            with (
                redirect_stderr(io.StringIO()),
                redirect_stdout(io.StringIO()),
                self.assertRaisesRegex(SystemExit, "/readyz returned a non-object"),
            ):
                wait_until_ready_ok(proc, output, port, timeout=5.0)
        finally:
            terminate_process(proc, output)
        self.assertIsNotNone(proc.returncode)
        self.assertTrue(output.stdout.is_finished())
        self.assertTrue(output.stderr.is_finished())
