"""Bounded compiler and CLI invocations shared by service workspace scenarios."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from process_containment import (
    DEFAULT_MAX_CAPTURED_OUTPUT_BYTES,
    InvocationError,
    ProcessContainmentPolicy,
    run_contained_command,
)

COMMAND_TIMEOUT_SECONDS = 180.0
CTL_COMMAND_TIMEOUT_SECONDS = 120.0


class WorkspaceCommandTimeout(RuntimeError):
    pass


class WorkspaceCommandExecutionError(RuntimeError):
    pass


def print_completed(result: subprocess.CompletedProcess[str]) -> None:
    print(result.stdout, end="")
    print(result.stderr, end="")


def require_success(result: subprocess.CompletedProcess[str], context: str) -> None:
    if result.returncode != 0:
        print_completed(result)
        raise SystemExit(f"{context} failed: rc={result.returncode}")


def nebula(
    binary: str,
    *args: str | Path,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
    timeout_sec: float = COMMAND_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[str]:
    command = [binary, *[str(arg) for arg in args]]
    try:
        result = run_contained_command(
            command,
            cwd=cwd,
            shell=False,
            env=os.environ.copy() if env is None else env,
            timeout_sec=timeout_sec,
            containment_policy=(
                ProcessContainmentPolicy.OS_ENFORCED_RECURSIVE
                if os.name == "nt"
                else ProcessContainmentPolicy.TRUSTED_COOPERATIVE
            ),
            combine_stderr=False,
            max_captured_bytes=DEFAULT_MAX_CAPTURED_OUTPUT_BYTES,
        )
    except InvocationError as exc:
        if exc.output:
            print(
                exc.output,
                end="" if exc.output.endswith("\n") else "\n",
                file=sys.stderr,
            )
        raise WorkspaceCommandExecutionError(
            f"Nebula workspace command infrastructure failure: {exc}"
        ) from exc
    if result.timed_out:
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        raise WorkspaceCommandTimeout(
            f"Nebula workspace command timed out after {timeout_sec:g}s"
        )
    return subprocess.CompletedProcess(
        command,
        result.returncode,
        result.stdout,
        result.stderr,
    )


def fetch_workspace(binary: str, root: Path, env: dict[str, str] | None = None) -> None:
    require_success(nebula(binary, "fetch", root, env=env), "workspace fetch")


def run_ctl(
    binary: str,
    root: Path,
    *args: str,
    env: dict[str, str] | None = None,
    out_dir: Path | None = None,
    no_build: bool = False,
    timeout_sec: float | None = None,
) -> subprocess.CompletedProcess[str]:
    run_env = dict(os.environ)
    if env is not None:
        run_env.update(env)
    cmd: list[str | Path] = ["run", root / "apps" / "ctl", "--run-gate", "none"]
    if out_dir is not None:
        cmd.extend(["--out-dir", out_dir])
    if no_build:
        cmd.append("--no-build")
    cmd.extend(["--", *args])
    if timeout_sec is None:
        timeout_sec = (
            CTL_COMMAND_TIMEOUT_SECONDS if no_build else COMMAND_TIMEOUT_SECONDS
        )
    return nebula(
        binary,
        *cmd,
        env=run_env,
        timeout_sec=timeout_sec,
    )
