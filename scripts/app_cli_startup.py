"""Measure a complete local ctl invocation separately from the in-process benchmark."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

if __package__:
    from .benchmark_metrics import InvalidMeasurement, percentile
else:
    from benchmark_metrics import InvalidMeasurement, percentile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "lib"))
try:
    import workspace_command
    from process_containment import (
        POSIX_CONTAINMENT_ANCHOR_FDS_ENV,
        InvocationError,
        cooperative_posix_spawn_pass_fds,
    )
finally:
    sys.path.pop(0)

CLI_PROJECT = "examples/release_control_plane_workspace/apps/ctl"
CLI_ARGS = ("--url", "http://127.0.0.1:40480/control/", "--json", "control-plane-validate")
EXPECTED_OUTPUT = b'{"base_url":"http://127.0.0.1:40480/control"}'
LAUNCH_COUNT = 21


def measure_launch(command: list[str], cwd: Path, env: dict[str, str], *, timeout: float = 10) -> int:
    """Time process creation through exit and pipe collection. Validate after stopping the clock."""
    try:
        pass_fds = cooperative_posix_spawn_pass_fds() if POSIX_CONTAINMENT_ANCHOR_FDS_ENV in os.environ else ()
        start = time.perf_counter_ns()
        result = subprocess.run(
            command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
            capture_output=True, timeout=timeout, check=False, pass_fds=pass_fds,
        )
        elapsed = time.perf_counter_ns() - start
    except subprocess.TimeoutExpired as exc:
        raise InvalidMeasurement(f"ctl launch timed out after {timeout:g}s") from exc
    except (InvocationError, OSError) as exc:
        raise InvalidMeasurement(f"cannot launch ctl: {exc}") from exc
    if result.returncode:
        raise InvalidMeasurement(f"ctl exited with status {result.returncode}")
    if result.stderr:
        raise InvalidMeasurement(f"ctl wrote {len(result.stderr)} unexpected stderr bytes")
    if result.stdout not in (EXPECTED_OUTPUT + b"\n", EXPECTED_OUTPUT + b"\r\n"):
        raise InvalidMeasurement("ctl did not emit the expected normalized base URL")
    if elapsed <= 0:
        raise InvalidMeasurement("non-positive ctl launch time")
    return elapsed


def measure_cli_startup(compiler: Path, workload_root: Path) -> dict[str, Any]:
    """Use a new binary for each run. The first launch is included and recorded separately."""
    with tempfile.TemporaryDirectory(dir=workload_root, prefix="ctl-") as tmp:
        directory = Path(tmp)
        build = directory / "build"
        build.mkdir()
        binary = build / ("ctl.exe" if os.name == "nt" else "ctl.out")
        try:
            result = workspace_command.nebula(
                str(compiler), "build", ROOT / CLI_PROJECT, "--mode", "release",
                "--out-dir", build, "-o", binary, cwd=directory, timeout_sec=600,
            )
        except (workspace_command.WorkspaceCommandTimeout, workspace_command.WorkspaceCommandExecutionError) as exc:
            raise InvalidMeasurement(f"ctl build failed: {exc}") from exc
        if result.returncode:
            raise InvalidMeasurement(f"ctl build exited with status {result.returncode}: {result.stderr[-2048:]}")
        if not binary.is_file():
            raise InvalidMeasurement("ctl build did not produce the requested executable")

        # Validation is local. Inherit only OS loader and temporary-directory settings.
        allowed = {"PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "TEMP", "TMP", "TMPDIR"}
        env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
        env.update(HOME=tmp, USERPROFILE=tmp, LANG="C")
        command = [str(binary), *CLI_ARGS]
        samples = [measure_launch(command, directory, env) for _ in range(LAUNCH_COUNT)]

    ordered = sorted(sample / 1_000_000 for sample in samples)
    return {
        "project": CLI_PROJECT,
        "argv": list(CLI_ARGS),
        "clock": "perf_counter_ns",
        "scope": "fresh_process",
        "page_cache": "uncontrolled",
        "samples": len(samples),
        "elapsed_ns": samples,
        "first_ms": samples[0] / 1_000_000,
        "mean_ms": sum(samples) / len(samples) / 1_000_000,
        "p50_ms": percentile(ordered, 0.50),
        "p90_ms": percentile(ordered, 0.90),
        "p99_ms": percentile(ordered, 0.99),
    }
