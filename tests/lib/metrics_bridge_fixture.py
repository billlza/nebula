"""Compile service examples before measuring startup, then serve their real observe logs."""

from __future__ import annotations

import os
import tempfile
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

from cli_service_workspace import http_request
from process_containment import LongLivedProcess
from service_probe import await_listener_bound, collect_observe_events, start_process
from workspace_command import nebula, require_success


def get(port: int, path: str, timeout: float = 2.0) -> tuple[int, str]:
    status, body, _ = http_request("127.0.0.1", port, "GET", path, timeout=timeout)
    return status, body


def _wait_healthy(proc: LongLivedProcess, name: str, port: int, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    last = "no response"
    while (remaining := deadline - time.monotonic()) > 0:
        if proc.poll() is not None:
            raise RuntimeError(
                f"service exited before {name} became healthy: rc={proc.returncode}"
            )
        try:
            status, body = get(port, "/healthz", min(1.0, remaining))
        except (ConnectionRefusedError, ConnectionResetError, TimeoutError) as error:
            last = str(error)
        else:
            if status == 200 and '"status":"ok"' in body:
                return
            last = f"HTTP {status} without the expected health response"
        time.sleep(max(0.0, min(0.1, deadline - time.monotonic())))
    raise TimeoutError(f"{name} did not become healthy: {last}")


@contextmanager
def metrics_service(
    compiler: str,
    project: Path,
    log: Path,
    server_factory: Callable[[tuple[str, int], Path], ThreadingHTTPServer],
    *,
    startup_timeout: float,
) -> Iterator[tuple[int, int]]:
    """Require verified reuse. Release the server and the service even if readiness fails."""
    with tempfile.TemporaryDirectory(dir=log.parent, prefix="service-build-") as tmp:
        build = Path(tmp).resolve()
        artifact = build / ("service.exe" if os.name == "nt" else "service.out")
        args = [str(project), "--out-dir", str(build), "-o", str(artifact)]
        require_success(nebula(compiler, "build", *args), "metrics service build")
        command = [
            compiler,
            "run",
            *args,
            "--run-gate",
            "none",
            "--reuse",
            "--diag-format",
            "json",
        ]
        env = {**os.environ, "NEBULA_BIND_HOST": "127.0.0.1", "NEBULA_PORT": "0"}
        with log.open("xb") as stream:
            proc, output = start_process(
                command, "listener_bound", env=env, stderr_log=stream
            )
            try:
                _, port = await_listener_bound(proc, output, timeout=startup_timeout)
                _, stderr = output.snapshots()
                events = collect_observe_events(stderr)
                if not any(item.get("code") == "NBL-CLI-REUSE" for item in events):
                    raise RuntimeError("service did not reuse the verified build")
                _wait_healthy(proc, "service", port, 20.0)
                with (
                    server_factory(("127.0.0.1", 0), log.resolve()) as server,
                    ThreadPoolExecutor(max_workers=1) as pool,
                ):
                    serving = pool.submit(server.serve_forever, poll_interval=0.2)
                    try:
                        _wait_healthy(proc, "metrics bridge", server.server_port, 10.0)
                        yield port, server.server_port
                    finally:
                        server.shutdown()
                        serving.result(timeout=5.0)
            finally:
                output.finish()
