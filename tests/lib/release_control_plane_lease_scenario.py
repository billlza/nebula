from __future__ import annotations

import time
from pathlib import Path

from concurrent_json_http import ConcurrentJsonHttpClient
from release_control_plane_lease_assertions import (
    assert_broker_claim_and_complete,
    assert_dag_sibling_complete,
    assert_worker_claim_and_complete,
    required_object,
    required_positive_int,
    required_string,
    require_status,
)
from release_control_plane_lease_context import (
    LeaseScenarioContext,
    LeaseScenarioFailure,
)
from release_control_plane_workspace import (
    start_prebuilt_service,
    terminate_process,
    wait_until_health_ok,
    write_private_text,
)


DRAIN_ATTEMPT_LIMIT = 20


def run_lease_concurrency_case(
    repo_root: Path,
    binary: str,
    root: Path,
    *,
    backend: str,
    postgres_dsn: str | None = None,
) -> None:
    if backend == "sqlite":
        if postgres_dsn is not None:
            raise ValueError("SQLite lease scenario must not receive a PostgreSQL DSN")
    elif backend == "postgres":
        if not isinstance(postgres_dsn, str) or not postgres_dsn.strip():
            raise ValueError("PostgreSQL lease scenario requires a non-empty DSN")
    else:
        raise ValueError(f"unsupported lease scenario backend: {backend!r}")

    context = LeaseScenarioContext.prepare(repo_root, binary, root)
    if backend == "sqlite":
        backend_env = {"APP_DATA_BACKEND": "sqlite"}
    else:
        dsn_file = context.root / "postgres.dsn"
        write_private_text(dsn_file, postgres_dsn)
        backend_env = {
            "APP_DATA_BACKEND": "postgres",
            "APP_POSTGRES_PREVIEW": "1",
            "APP_POSTGRES_DSN_FILE": str(dsn_file),
        }
    _run_lane(context, backend, backend_env)


def _run_lane(
    context: LeaseScenarioContext,
    lane_name: str,
    backend_env: dict[str, str],
) -> None:
    tokens = context.tokens
    service_env = {
        "APP_STATE_DIR": str(context.state_dir / lane_name),
        "APP_EXTERNAL_BROKER_PREVIEW": "1",
        "APP_EXTERNAL_BROKER_URL": "http://127.0.0.1:1",
        "APP_AUTH_REQUIRED": "1",
        "APP_ADMIN_TOKEN": tokens.admin,
        "APP_WRITE_TOKEN": tokens.writer,
        "APP_READ_TOKEN": tokens.reader,
        "APP_WORKER_TOKEN": tokens.worker,
        **backend_env,
    }
    process, service_output, port = start_prebuilt_service(
        context.service_binary,
        service_env,
    )
    try:
        wait_until_health_ok(process, service_output, port)
        base_url = f"http://127.0.0.1:{port}"
        context.validate_control_plane(base_url)
        client = context.http_client(port)
        _drain_worker_leases(client)
        _drain_broker_messages(client)
        app_name = f"lease-{lane_name}-{time.time_ns()}"
        assert_worker_claim_and_complete(context, client, base_url, app_name)
        assert_broker_claim_and_complete(client)
        assert_dag_sibling_complete(
            context,
            client,
            base_url,
            f"{app_name}-dag",
        )
    finally:
        terminate_process(process, service_output)


def _drain_worker_leases(client: ConcurrentJsonHttpClient) -> None:
    for _ in range(DRAIN_ATTEMPT_LIMIT):
        response = client.post(
            "/v1/workers/claim",
            {"worker_id": "drain-worker", "task_kind": "apply_release"},
        )
        require_status(response, 200, "worker drain claim")
        if response.body.get("outcome") == "idle":
            return
        lease = required_object(response.body, "lease", "worker drain claim")
        lease_id = required_string(lease, "lease_id", "worker drain claim")
        complete = client.post(
            f"/v1/workers/leases/{lease_id}/complete",
            {
                "worker_id": "drain-worker",
                "status": "succeeded",
                "result_message": "drained",
                "result_payload": None,
            },
        )
        require_status(complete, 200, "worker drain complete")
    raise LeaseScenarioFailure("worker drain did not converge")


def _drain_broker_messages(client: ConcurrentJsonHttpClient) -> None:
    for _ in range(DRAIN_ATTEMPT_LIMIT):
        response = client.post(
            "/v1/broker/outbox/claim",
            {
                "worker_id": "drain-broker",
                "topic": "workflow.run.created",
                "now_unix_ms": 9999999999999,
            },
        )
        require_status(response, 200, "broker drain claim")
        if response.body.get("outcome") == "empty":
            return
        message = required_object(response.body, "message", "broker drain claim")
        meta = required_object(message, "meta", "broker drain claim")
        message_id = required_positive_int(message, "message_id", "broker drain claim")
        lease_id = required_string(meta, "lease_id", "broker drain claim")
        complete = client.post(
            f"/v1/broker/outbox/{message_id}/complete",
            {
                "worker_id": "drain-broker",
                "lease_id": lease_id,
                "status": "published",
                "result_message": "drained",
                "next_attempt_unix_ms": 0,
            },
        )
        require_status(complete, 200, "broker drain complete")
    raise LeaseScenarioFailure("broker drain did not converge")
