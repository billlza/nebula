"""Authenticated release service fixture shared by SQLite and private-cluster recovery tests."""

from __future__ import annotations

import json
import os
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from release_control_plane_workspace import (
    build_service_binary,
    copy_example,
    fetch_workspace,
    http_request,
    start_prebuilt_service,
    terminate_process,
    wait_until_health_ok,
    write_private_text,
)

REPO = Path(__file__).resolve().parents[2]
OPS = REPO / "examples/release_control_plane_workspace/deploy/operations"
KEY = "/v1/configs/control-plane/prod/feature.flag"


class Plane:
    def __init__(self, compiler: str, root: Path):
        workspace = root / "workspace"
        copy_example(REPO, workspace)
        env = dict(os.environ, NEBULA_BACKEND_SDK_ROOT=str(REPO / "official"))
        fetch_workspace(compiler, workspace, env=env)
        self.exe = build_service_binary(compiler, workspace, env=env)
        self.settings = {"APP_AUTH_REQUIRED": "1"}
        self.tokens = {}
        for role in ("read", "write", "admin", "worker"):
            token = secrets.token_hex(24)
            self.tokens[role] = token
            write_private_text(root / role, token)
            self.settings[f"APP_{role.upper()}_TOKEN_FILE"] = str(root / role)

    @contextmanager
    def serve(self, state: Path, **settings: str) -> Iterator[int]:
        state.mkdir(mode=0o700, exist_ok=True)
        env = dict(self.settings, APP_STATE_DIR=str(state), **settings)
        proc, output, port = start_prebuilt_service(self.exe, env)
        try:
            wait_until_health_ok(proc, output, port)
            yield port
        finally:
            terminate_process(proc, output)

    def request(
        self,
        port: int,
        path: str = "/readyz",
        expected: int = 200,
        *,
        role: str = "",
        put: bool = False,
        revision: int = 0,
    ) -> dict:
        headers = {"Connection": "close"}
        if role:
            headers["Authorization"] = "Bearer " + self.tokens[role]
        body = None
        if put:
            if revision:
                headers["If-Match"] = str(revision)
            headers["Content-Type"] = "application/json"
            body = json.dumps(
                {
                    "description": "recovery",
                    "value": {
                        "kind": "bool",
                        "string_value": "",
                        "bool_value": not revision,
                        "int_value": 0,
                    },
                }
            ).encode()
        status, payload, _ = http_request(
            "127.0.0.1", port, "PUT" if put else "GET", path, body, headers
        )
        if status != expected or any(t in payload for t in self.tokens.values()):
            raise AssertionError(
                f"{path} expected {expected}, got {status} or unsafe response"
            )
        return json.loads(payload)

    def check(self, port: int, entry: dict) -> None:
        self.request(port)
        self.request(port, KEY, 401)
        self.request(port, KEY, 403, role="read", put=True)
        assert self.request(port, KEY, role="read")["entry"] == entry
        rows = self.request(port, KEY + "/history", role="read")["revisions"]
        assert sorted(r["revision_id"] for r in rows) == list(
            range(1, entry["revision_id"] + 1)
        )
