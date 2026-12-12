#!/usr/bin/env python3
"""Contained hosted-registry contract scenarios with owned service cleanup."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from urllib import error, request

from process_containment import (
    ContainedCommandResult,
    ProcessContainmentPolicy,
    run_contained_command,
)
from service_probe import start_process, terminate_process


COMMAND_TIMEOUT_SECONDS = 90.0
SERVER_START_TIMEOUT_SECONDS = 10.0
MAX_CAPTURED_OUTPUT_BYTES = 1024 * 1024
TEST_TOKEN = "dev-token"


class HostedRegistryScenarioError(RuntimeError):
    pass


def containment_policy() -> ProcessContainmentPolicy:
    return (
        ProcessContainmentPolicy.OS_ENFORCED_RECURSIVE
        if os.name == "nt"
        else ProcessContainmentPolicy.TRUSTED_COOPERATIVE
    )


def run_command(
    command: list[str],
    expected_rc: int,
    context: str,
    *,
    env: dict[str, str] | None = None,
) -> ContainedCommandResult:
    result = run_contained_command(
        command,
        cwd=Path.cwd(),
        shell=False,
        env=os.environ.copy() if env is None else dict(env),
        timeout_sec=COMMAND_TIMEOUT_SECONDS,
        containment_policy=containment_policy(),
        combine_stderr=False,
        max_captured_bytes=MAX_CAPTURED_OUTPUT_BYTES,
    )
    if result.timed_out:
        raise HostedRegistryScenarioError(f"{context} timed out")
    if not result.containment_complete:
        raise HostedRegistryScenarioError(f"{context} containment did not converge")
    if result.returncode != expected_rc:
        raise HostedRegistryScenarioError(
            f"{context} returned {result.returncode}, expected {expected_rc}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def wait_for_server(port_file: Path, process, output) -> int:
    deadline = time.monotonic() + SERVER_START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            stdout, stderr = output.snapshots()
            raise HostedRegistryScenarioError(
                f"registry server exited before readiness: rc={process.returncode}\n"
                f"stdout:\n{stdout}\nstderr:\n{stderr}"
            )
        try:
            port_text = port_file.read_text(encoding="ascii").strip()
            port = int(port_text)
            if not 0 < port <= 65535:
                raise ValueError("port is outside the TCP range")
            with request.urlopen(
                f"http://127.0.0.1:{port}/healthz", timeout=0.2
            ) as response:
                if response.status == 200:
                    return port
        except (FileNotFoundError, ValueError, error.URLError, TimeoutError):
            time.sleep(0.05)
    raise HostedRegistryScenarioError("registry server health probe timed out")


def require_contains(text: str, expected: str, context: str) -> None:
    if expected not in text:
        raise HostedRegistryScenarioError(f"{context} did not contain {expected!r}: {text!r}")


def run_mvp(
    binary: Path,
    client_script: Path,
    root: Path,
    server_url: str,
    *,
    app_marker: str = "hosted-registry-ok",
    command_env: dict[str, str] | None = None,
) -> None:
    publish = run_command(
        [
            str(binary),
            "publish",
            str(root / "dep"),
            "--registry-url",
            server_url,
            "--registry-token",
            TEST_TOKEN,
        ],
        0,
        "hosted registry publish",
        env=command_env,
    )
    require_contains(publish.stdout, "published: hosted_dep@1.2.3", "publish output")
    print("published: hosted_dep@1.2.3")

    listing = run_command(
        [
            sys.executable,
            str(client_script),
            "--server",
            server_url,
            "--token",
            TEST_TOKEN,
            "list",
        ],
        0,
        "hosted registry list",
        env=command_env,
    )
    (root / "list.out").write_text(listing.stdout, encoding="utf-8")
    require_contains(listing.stdout, "hosted_dep 1.2.3", "registry listing")

    run_command(
        [
            str(binary),
            "fetch",
            str(root / "app"),
            "--registry-url",
            server_url,
            "--registry-token",
            TEST_TOKEN,
        ],
        0,
        "hosted registry fetch",
        env=command_env,
    )
    required = (
        root / "app" / "nebula.lock",
        root / "app" / ".nebula" / "registry" / "hosted_dep" / "1.2.3" / "nebula.toml",
    )
    if not all(path.is_file() for path in required):
        raise HostedRegistryScenarioError("registry fetch did not materialize required files")
    lock_text = required[0].read_text(encoding="utf-8")
    if (
        'source_kind = "registry"' not in lock_text
        or 'source_hint = "hosted_dep@1.2.3"' not in lock_text
    ):
        raise HostedRegistryScenarioError("lockfile is missing its mirrored registry source")

    run = run_command(
        [str(binary), "run", str(root / "app"), "--run-gate", "none"],
        0,
        "hosted registry application run",
        env=command_env,
    )
    require_contains(run.stdout, app_marker, "application output")
    print(app_marker)


def run_immutable(binary: Path, root: Path, server_url: str) -> None:
    publish_command = [
        str(binary),
        "publish",
        str(root / "dep"),
        "--registry-url",
        server_url,
        "--registry-token",
        TEST_TOKEN,
    ]
    run_command(publish_command, 0, "initial immutable publish")
    (root / "dep" / "src" / "lib.nb").write_text(
        "module lib\n\nfn value() -> Int {\n  return 2\n}\n", encoding="utf-8"
    )
    rejected = run_command(publish_command, 1, "immutable drift publish")
    combined = rejected.stdout + rejected.stderr
    (root / "push.out").write_text(combined, encoding="utf-8")
    require_contains(combined, "package version is immutable", "immutable rejection")


def run_scenario(
    name: str,
    binary: Path,
    root: Path,
    *,
    server_script: Path | None = None,
    client_script: Path | None = None,
    command_env: dict[str, str] | None = None,
) -> None:
    repo_root = Path(os.environ["NEBULA_REPO_ROOT"]).resolve()
    selected_server = server_script or repo_root / "tooling" / "registry" / "server.py"
    selected_client = client_script or repo_root / "tooling" / "registry" / "client.py"
    if not selected_server.is_file() or not selected_client.is_file():
        raise HostedRegistryScenarioError("selected registry helper scripts do not exist")
    runtime_root = (root / "runtime").resolve()
    runtime_root.mkdir(parents=True, exist_ok=True)
    port_file = runtime_root / "server.port"
    if port_file.exists():
        port_file.unlink()
    command = [
        sys.executable,
        str(selected_server),
        "serve",
        "--root",
        str(runtime_root),
        "--host",
        "127.0.0.1",
        "--port",
        "0",
        "--token",
        TEST_TOKEN,
        "--port-file",
        str(port_file),
    ]
    process, output = start_process(
        command,
        "hosted_registry_unused_observe_event",
        max_captured_bytes=MAX_CAPTURED_OUTPUT_BYTES,
        thread_name_prefix="hosted-registry-scenario",
    )
    try:
        port = wait_for_server(port_file, process, output)
        server_url = f"http://127.0.0.1:{port}"
        if name == "mvp":
            run_mvp(binary, selected_client, root, server_url, command_env=command_env)
        elif name == "installed":
            run_mvp(
                binary,
                selected_client,
                root,
                server_url,
                app_marker="hosted-registry-installed-ok",
                command_env=command_env,
            )
            print("installed-hosted-registry-ok")
        elif name == "immutable":
            run_immutable(binary, root, server_url)
        elif name == "cleanup-failure":
            raise HostedRegistryScenarioError("intentional failure after registry readiness")
        else:
            raise HostedRegistryScenarioError(f"unknown registry scenario: {name}")
    finally:
        cleanup_succeeded = terminate_process(process, output)
        # `terminate_process` raises when cleanup fails on the normal path.  If
        # a scenario error is already active, it preserves that primary error
        # and attaches any cleanup failure as a note.  Do not replace the
        # primary failure with a second exception here.
        if (
            cleanup_succeeded
            and process.containment_complete
            and process.returncode is not None
        ):
            print("registry-service-cleanup-ok")


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[1] not in {"mvp", "immutable", "cleanup-failure"}:
        raise SystemExit(
            "usage: hosted_registry_scenario.py "
            "{mvp|immutable|cleanup-failure} NEBULA_BINARY WORK_ROOT"
        )
    binary = Path(argv[2]).resolve()
    root = Path(argv[3]).resolve()
    if not binary.is_file():
        raise SystemExit(f"Nebula binary does not exist: {binary}")
    run_scenario(argv[1], binary, root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
