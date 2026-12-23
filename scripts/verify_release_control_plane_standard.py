from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tests" / "lib"))
try:
    from release_control_plane_workspace import (
        copy_example,
        fetch_workspace,
        http_request,
        require_success,
        run_ctl,
        start_service,
        terminate_process,
        wait_until_health_ok,
        wait_until_ready_ok,
    )
finally:
    sys.path.pop(0)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Verify the release-control-plane publishable internal-app standard")
    p.add_argument("--binary", required=True, help="path to the nebula compiler binary")
    p.add_argument("--work-dir", default="", help="parent for a new, retained workspace (defaults to temporary storage)")
    p.add_argument("--keep-work-dir", action="store_true", help="keep the workspace even when --work-dir is omitted")
    return p.parse_args()


@contextmanager
def verification_root(work_dir: str, *, keep: bool) -> Iterator[Path]:
    # A caller can reuse a directory or run several verifications in parallel.
    # Only the temporary directory we created is ours to clean up.
    if work_dir or keep:
        parent = Path(work_dir).resolve() if work_dir else None
        if parent is not None:
            parent.mkdir(parents=True, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="rcp-", dir=parent))
        print(f"retaining verification directory: {root}", file=sys.stderr)
        yield root
    else:
        with tempfile.TemporaryDirectory(prefix="rcp-") as scratch:
            yield Path(scratch)


def ctl(binary: Path, root: Path, *args: str, out_dir: Path, no_build: bool = True) -> subprocess.CompletedProcess[str]:
    result = run_ctl(str(binary), root, *args, out_dir=out_dir, no_build=no_build)
    require_success(result, "ctl " + " ".join(args[:3]))
    return result


def ctl_json(binary: Path, root: Path, *args: str, out_dir: Path, no_build: bool = True) -> dict[str, Any]:
    proc = ctl(binary, root, *args, "--json", out_dir=out_dir, no_build=no_build)
    return json.loads(proc.stdout)


def require_static_asset_contract(root: Path) -> None:
    checks = {
        root / "deploy" / "README.md": [
            "operations/",
            "workflow event submit",
            "worker claim/heartbeat/complete",
        ],
        root / "deploy" / "operations" / "README.md": [
            "## Publishable Internal-App Verification",
            "scripts/verify_release_control_plane_standard.py",
            "SQLite Backup",
            "Postgres Backup",
            "Upgrade And Migration",
            "Drain, Health, And Logs",
            "Common Failure Triage",
            "/var/log/nebula/release-control-plane.observe.ndjson",
        ],
        root / "deploy" / "systemd" / "release-control-plane.service": [
            "EnvironmentFile=/etc/nebula/release-control-plane.env",
            "ExecStart=/srv/release-control-plane/.service-out/main.out",
            "StandardError=append:/var/log/nebula/release-control-plane.observe.ndjson",
            "NoNewPrivileges=true",
            "Type=notify",
            "NotifyAccess=main",
            "Environment=NEBULA_SYSTEMD_WATCHDOG=1 NEBULA_SYSTEMD_FDSTORE=1",
            "FileDescriptorStoreMax=1",
            "FileDescriptorStorePreserve=restart",
            "NonBlocking=yes",
            "WatchdogSec=90s",
            "WatchdogSignal=SIGKILL",
            "KillMode=control-group",
            "OOMPolicy=kill",
            "MemoryHigh=384M",
            "MemoryMax=512M",
            "MemorySwapMax=0",
            "TasksMax=128",
            "StartLimitIntervalSec=10min",
            "StartLimitBurst=4",
            "Restart=on-failure",
            "RestartSec=5s",
        ],
        root / "deploy" / "systemd" / "release-control-plane.env.example": [
            "APP_DATA_BACKEND=sqlite",
            "APP_AUTH_REQUIRED=1",
            "NEBULA_DRAIN_FILE=/run/release-control-plane/drain",
            "APP_READ_TOKEN_FILE=/run/release-control-plane-secrets/read.token",
            "APP_WORKER_TOKEN_FILE=/run/release-control-plane-secrets/worker.token",
            "# APP_POSTGRES_PREVIEW=1",
        ],
        root / "deploy" / "logrotate" / "release-control-plane.observe": [
            "/var/log/nebula/release-control-plane.observe.ndjson",
            "copytruncate",
            "rotate 8",
        ],
        root / "deploy" / "secrets" / "README.md": [
            "read.token",
            "write.token",
            "admin.token",
            "worker.token",
            "startup-only",
            "Do not commit real values.",
        ],
        root / "deploy" / "container" / "README.md": [
            "deploy/operations/README.md",
            "APP_DATA_BACKEND=sqlite",
            "APP_POSTGRES_DSN_FILE",
        ],
        root / "deploy" / "k8s" / "README.md": [
            "backup-before-upgrade flow",
            "APP_POSTGRES_DSN_FILE",
            "worker lane",
        ],
    }
    for path, fragments in checks.items():
        text = path.read_text(encoding="utf-8")
        for fragment in fragments:
            if fragment not in text:
                raise SystemExit(f"{path.relative_to(root)} missing required fragment: {fragment!r}")


def verify_route_boundaries(port: int, reader_token: str) -> None:
    # Path and method selection precede authorization. In particular, a PUT
    # to a workflow run must never reach the definition writer.
    for method, path, expected in (
        ("POST", "/healthz", 405),
        ("POST", "/readyz", 405),
        ("GET", "/v1/info", 200),
        ("POST", "/v1/info", 405),
        ("GET", "/v1/auth/whoami", 401),
        ("GET", "/v1/platform/capabilities", 401),
        ("PUT", "/v1/platform/capabilities", 405),
        ("POST", "/v1/runner/apply-once", 401),
        ("GET", "/v1/runner/apply-once", 405),
        ("PUT", "/v1/workflows/control-plane/prod/runs", 405),
        ("PUT", "/v1/workflows/control-plane/prod/runs/1", 405),
        ("GET", "/v1/workflows/control-plane/prod/events", 405),
        ("DELETE", "/v1/configs/control-plane/prod/key/history", 405),
        ("PUT", "/v1/configs/control-plane/prod/snapshots/1", 405),
        ("GET", "/v1/unknown", 404),
    ):
        status, _, _ = http_request("127.0.0.1", port, method, path)
        if status != expected:
            raise SystemExit(f"{method} {path} returned {status}, expected {expected}")
    status, body, _ = http_request(
        "127.0.0.1", port, "POST", "/v1/runner/apply-once",
        headers={"Authorization": f"Bearer {reader_token}"},
    )
    if status != 403 or "ops.run_apply_once" not in body:
        raise SystemExit(f"reader did not receive the expected runner permission denial (HTTP {status})")


def verify_publishable_standard(binary: Path, root: Path) -> None:
    require_static_asset_contract(root)
    fetch_workspace(str(binary), root)

    state_dir = root / "state"
    ctl_out = root / ".ctl-out"
    admin_token = "admin-standard-token"
    writer_token = "writer-standard-token"
    reader_token = "reader-standard-token"
    worker_token = "worker-standard-token"
    service_env = {
        "APP_STATE_DIR": str(state_dir),
        "APP_EXTERNAL_BROKER_PREVIEW": "1",
        "APP_EXTERNAL_BROKER_URL": "http://127.0.0.1:1",
        "APP_AUTH_REQUIRED": "1",
        "APP_ADMIN_TOKEN": admin_token,
        "APP_WRITE_TOKEN": writer_token,
        "APP_READ_TOKEN": reader_token,
        "APP_WORKER_TOKEN": worker_token,
    }

    proc, output, port = start_service(str(binary), root, service_env, startup_timeout=15.0)
    try:
        wait_until_health_ok(proc, output, port)
        wait_until_ready_ok(proc, output, port)
        verify_route_boundaries(port, reader_token)
        base_url = f"http://127.0.0.1:{port}"
        ctl(binary, root, "control-plane-validate", "--url", base_url, out_dir=ctl_out, no_build=False)

        status = ctl(binary, root, "status", "--url", base_url, "--token", reader_token, out_dir=ctl_out)
        if "status=ok" not in status.stdout:
            raise SystemExit(f"ctl status did not report ok: {status.stdout!r}")

        whoami = ctl_json(binary, root, "auth", "whoami", "--url", base_url, "--token", admin_token, out_dir=ctl_out)
        if whoami.get("actor") != "admin" or whoami.get("role") != "admin":
            raise SystemExit(f"unexpected whoami payload: {whoami!r}")

        config_put = ctl_json(
            binary, root,
            "config", "put",
            "--app", "control-plane",
            "--channel", "prod",
            "--key", "feature.flag",
            "--bool", "true",
            "--description", "publishable internal app standard",
            "--url", base_url,
            "--token", writer_token,
            out_dir=ctl_out,
        )
        config_revision = config_put.get("entry", {}).get("revision_id")
        if config_revision != 1:
            raise SystemExit(f"unexpected config revision: {config_put!r}")

        config_get = ctl_json(
            binary, root,
            "config", "get",
            "--app", "control-plane",
            "--channel", "prod",
            "--key", "feature.flag",
            "--url", base_url,
            "--token", reader_token,
            out_dir=ctl_out,
        )
        config_value = config_get.get("entry", {}).get("value", {})
        if config_value.get("kind") != "bool" or config_value.get("bool_value") is not True:
            raise SystemExit(f"unexpected config get payload: {config_get!r}")

        release_put = ctl_json(
            binary, root,
            "release", "put",
            "--app", "control-plane",
            "--channel", "prod",
            "--version", "2026.04.24",
            "--config-revision", str(config_revision),
            "--description", "publishable desired state",
            "--url", base_url,
            "--token", writer_token,
            out_dir=ctl_out,
        )
        if release_put.get("entry", {}).get("revision_id") != 1:
            raise SystemExit(f"unexpected release put payload: {release_put!r}")

        release_get = ctl_json(
            binary, root,
            "release", "get",
            "--app", "control-plane",
            "--channel", "prod",
            "--url", base_url,
            "--token", reader_token,
            out_dir=ctl_out,
        )
        if release_get.get("entry", {}).get("version") != "2026.04.24":
            raise SystemExit(f"unexpected release get payload: {release_get!r}")

        approval = ctl_json(
            binary, root,
            "approval", "decide",
            "--app", "control-plane",
            "--channel", "prod",
            "--if-match", "1",
            "--decision", "approved",
            "--reason", "publishable standard gate",
            "--url", base_url,
            "--token", admin_token,
            out_dir=ctl_out,
        )
        if approval.get("decision", {}).get("decision") != "approved":
            raise SystemExit(f"unexpected approval payload: {approval!r}")

        apply_run = ctl_json(
            binary, root,
            "release", "apply",
            "--app", "control-plane",
            "--channel", "prod",
            "--if-match", "1",
            "--url", base_url,
            "--token", writer_token,
            out_dir=ctl_out,
        )
        run_id = apply_run.get("run", {}).get("run_id")
        if not isinstance(run_id, int) or run_id <= 0:
            raise SystemExit(f"release apply did not create a workflow run: {apply_run!r}")

        broker_claim = ctl_json(
            binary, root,
            "broker", "outbox", "claim",
            "--worker-id", "standard-broker",
            "--topic", "workflow.run.created",
            "--now-unix-ms", "1000",
            "--url", base_url,
            "--token", worker_token,
            out_dir=ctl_out,
        )
        message = broker_claim.get("message", {})
        if broker_claim.get("outcome") != "claimed" or message.get("topic") != "workflow.run.created":
            raise SystemExit(f"broker outbox did not claim workflow.run.created: {broker_claim!r}")

        broker_done = ctl_json(
            binary, root,
            "broker", "outbox", "complete",
            "--worker-id", "standard-broker",
            "--message-id", str(message.get("message_id")),
            "--lease-id", str(message.get("meta", {}).get("lease_id")),
            "--status", "published",
            "--message", "standard published",
            "--url", base_url,
            "--token", worker_token,
            out_dir=ctl_out,
        )
        if broker_done.get("message", {}).get("status") != "published":
            raise SystemExit(f"broker outbox did not publish: {broker_done!r}")

        worker_claim = ctl_json(
            binary, root,
            "worker", "claim",
            "--worker-id", "standard-worker",
            "--task-kind", "apply_release",
            "--url", base_url,
            "--token", worker_token,
            out_dir=ctl_out,
        )
        lease = worker_claim.get("lease", {})
        if worker_claim.get("outcome") != "claimed" or lease.get("task_kind") != "apply_release":
            raise SystemExit(f"worker did not claim apply_release lease: {worker_claim!r}")

        worker_heartbeat = ctl_json(
            binary, root,
            "worker", "heartbeat",
            "--worker-id", "standard-worker",
            "--lease-id", str(lease.get("lease_id")),
            "--url", base_url,
            "--token", worker_token,
            out_dir=ctl_out,
        )
        if worker_heartbeat.get("lease", {}).get("lease_id") != lease.get("lease_id"):
            raise SystemExit(f"worker heartbeat did not preserve the claimed lease: {worker_heartbeat!r}")

        worker_done = ctl_json(
            binary, root,
            "worker", "complete",
            "--worker-id", "standard-worker",
            "--lease-id", str(lease.get("lease_id")),
            "--status", "succeeded",
            "--message", "standard apply complete",
            "--url", base_url,
            "--token", worker_token,
            out_dir=ctl_out,
        )
        run_status = worker_done.get("run", {}).get("meta", {}).get("status")
        if run_status not in {"completed", "applied"}:
            raise SystemExit(f"worker completion left unexpected run status: {worker_done!r}")

        workflow_view = ctl_json(
            binary, root,
            "workflow", "run",
            "--app", "control-plane",
            "--channel", "prod",
            "--run-id", str(run_id),
            "--url", base_url,
            "--token", reader_token,
            out_dir=ctl_out,
        )
        if workflow_view.get("run", {}).get("meta", {}).get("status") not in {"completed", "applied"}:
            raise SystemExit(f"workflow run did not complete: {workflow_view!r}")

        audit = ctl_json(
            binary, root,
            "audit", "list",
            "--app", "control-plane",
            "--channel", "prod",
            "--url", base_url,
            "--token", reader_token,
            out_dir=ctl_out,
        )
        event_kinds = {event.get("event_kind") for event in audit.get("events", [])}
        for expected in [
            "config_upserted",
            "release_upserted",
            "approval_decided",
            "release_apply_requested",
            "release_apply_completed",
        ]:
            if expected not in event_kinds:
                raise SystemExit(f"missing audit event {expected!r}: {sorted(event_kinds)!r}")
    finally:
        terminate_process(proc, output)


def main() -> int:
    args = parse_args()
    binary = Path(args.binary).resolve()
    if not binary.is_file():
        raise SystemExit(f"nebula binary not found: {binary}")

    with verification_root(args.work_dir, keep=args.keep_work_dir) as root:
        workspace = root / "release_control_plane_workspace"
        copy_example(REPO_ROOT, workspace)
        verify_publishable_standard(binary, workspace)
    print("release-control-plane-publishable-standard-ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
