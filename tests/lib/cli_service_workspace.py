from __future__ import annotations

import http.client
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

from process_containment import LongLivedProcess
from service_probe import (
    ServiceProbeOutput,
    fail_with_output,
    wait_for_listener_bound,
)
from service_probe import start_process as start_captured_process
from service_probe import terminate_process as terminate_captured_process
from workspace_command import (
    fetch_workspace,
    nebula,
    print_completed,
    require_success,
    run_ctl,
)

__all__ = [
    "build_service_binary",
    "copy_example",
    "fetch_workspace",
    "http_request",
    "json_request",
    "nebula",
    "print_completed",
    "require_success",
    "run_ctl",
    "start_service",
    "terminate_process",
    "wait_until_health_ok",
    "wait_until_ready_status",
]


def copy_example(repo_root: Path, dest: Path) -> None:
    if dest.is_symlink():
        dest.unlink()
    elif dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(repo_root / "examples" / "cli_service_workspace", dest)
    ctl_manifest = dest / "apps" / "ctl" / "nebula.toml"
    if ctl_manifest.exists():
        text = ctl_manifest.read_text(encoding="utf-8")
        text = text.replace(
            'tls = { path = "../../../../official/nebula-tls" }',
            f'tls = {{ path = "{repo_root / "official" / "nebula-tls"}" }}',
        )
        ctl_manifest.write_text(text, encoding="utf-8")
    lock_path = dest / "nebula.lock"
    if lock_path.exists():
        lock_path.unlink()


def build_service_binary(binary: str, root: Path) -> Path:
    out_dir = root / ".service-out"
    require_success(
        nebula(binary, "build", root / "apps" / "service", "--out-dir", out_dir),
        "service build",
    )
    return out_dir / "main.out"


def start_service(
    binary: str,
    root: Path,
    extra_env: dict[str, str] | None = None,
) -> tuple[LongLivedProcess, ServiceProbeOutput, int]:
    service_binary = build_service_binary(binary, root)
    env = {
        **os.environ,
        "NEBULA_BIND_HOST": "127.0.0.1",
        "NEBULA_PORT": "0",
    }
    if extra_env is not None:
        env.update(extra_env)
    proc, service_output = start_captured_process(
        [str(service_binary)],
        "listener_bound",
        env=env,
    )
    _, port = wait_for_listener_bound(proc, service_output)
    return proc, service_output, port


def terminate_process(
    proc: LongLivedProcess,
    service_output: ServiceProbeOutput,
) -> None:
    terminate_captured_process(proc, service_output)


def wait_until_health_ok(
    proc: LongLivedProcess,
    service_output: ServiceProbeOutput,
    port: int,
    timeout: float = 20.0,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            fail_with_output(
                proc,
                service_output,
                f"service exited before /healthz became ready: rc={proc.returncode}",
            )
        try:
            status, body, _ = http_request("127.0.0.1", port, "GET", "/healthz")
            if status == 200:
                payload = json.loads(body)
                if payload.get("status") == "ok":
                    return
        except (OSError, http.client.HTTPException, json.JSONDecodeError):
            time.sleep(0.1)
    fail_with_output(proc, service_output, "service did not become healthy in time")


def wait_until_ready_status(
    proc: LongLivedProcess,
    service_output: ServiceProbeOutput,
    port: int,
    expected_status: int,
    expected_state: str,
    timeout: float = 10.0,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            fail_with_output(
                proc,
                service_output,
                "service exited before /readyz became "
                f"{expected_status}: rc={proc.returncode}",
            )
        try:
            status, body, _ = http_request("127.0.0.1", port, "GET", "/readyz")
            payload = json.loads(body)
            if status == expected_status and payload.get("status") == expected_state:
                return
        except (OSError, http.client.HTTPException, json.JSONDecodeError):
            time.sleep(0.1)
    fail_with_output(
        proc,
        service_output,
        f"service did not reach /readyz={expected_status}/{expected_state}",
    )


def http_request(host: str,
                 port: int,
                 method: str,
                 path: str,
                 body: bytes | None = None,
                 headers: dict[str, str] | None = None,
                 *,
                 timeout: float = 5.0) -> tuple[int, str, list[tuple[str, str]]]:
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        payload = resp.read().decode("utf-8")
        return resp.status, payload, resp.getheaders()
    finally:
        conn.close()


def json_request(host: str,
                 port: int,
                 method: str,
                 path: str,
                 payload: Any | None = None,
                 headers: dict[str, str] | None = None) -> tuple[int, dict[str, Any]]:
    merged_headers = {"Accept": "application/json"}
    if headers:
        merged_headers.update(headers)
    body: bytes | None = None
    if payload is not None:
        merged_headers["Content-Type"] = "application/json; charset=utf-8"
        body = json.dumps(payload).encode("utf-8")
    status, raw_body, _ = http_request(host, port, method, path, body=body, headers=merged_headers)
    return status, json.loads(raw_body)
