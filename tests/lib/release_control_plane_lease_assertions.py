from __future__ import annotations

from concurrent_json_http import (
    ConcurrentJsonHttpClient,
    JsonPostRequest,
    JsonResponse,
)
from release_control_plane_lease_context import (
    LeaseScenarioContext,
    LeaseScenarioFailure,
)


CONCURRENT_CLAIM_COUNT = 10


def assert_worker_claim_and_complete(
    context: LeaseScenarioContext,
    client: ConcurrentJsonHttpClient,
    base_url: str,
    app_name: str,
) -> None:
    context.setup_workflow(base_url, app_name, ("apply",))
    context.ctl_json(
        "workflow event submit",
        base_url,
        context.tokens.writer,
        "workflow",
        "event",
        "submit",
        "--app",
        app_name,
        "--channel",
        "prod",
        "--event-id",
        f"{app_name}-event",
        "--event-kind",
        "release_apply_requested",
        "--release-revision",
        "1",
    )
    bodies = [
        {"worker_id": f"worker-{index}", "task_kind": "apply_release"}
        for index in range(CONCURRENT_CLAIM_COUNT)
    ]
    responses = client.post_many("/v1/workers/claim", bodies)
    claimed_indices = _claimed_indices(responses, "claimed")
    idle_count = _outcome_count(responses, "idle")
    if len(claimed_indices) != 1 or idle_count != CONCURRENT_CLAIM_COUNT - 1:
        raise LeaseScenarioFailure(
            "worker concurrent claim expected 1 claimed/9 idle, got: "
            f"{responses!r}"
        )
    claimed_index = claimed_indices[0]
    lease = required_object(
        responses[claimed_index].body,
        "lease",
        "worker concurrent claim",
    )
    lease_id = required_string(lease, "lease_id", "worker concurrent claim")
    completion = {
        "worker_id": bodies[claimed_index]["worker_id"],
        "status": "succeeded",
        "result_message": "done",
        "result_payload": None,
    }
    completes = client.post_many(
        f"/v1/workers/leases/{lease_id}/complete",
        [completion, completion],
    )
    _require_single_success_and_conflict(completes, "worker duplicate complete")


def assert_broker_claim_and_complete(client: ConcurrentJsonHttpClient) -> None:
    responses = client.post_many(
        "/v1/broker/outbox/claim",
        [
            {
                "worker_id": f"broker-{index}",
                "topic": "workflow.run.created",
                "now_unix_ms": 9999999999999,
            }
            for index in range(CONCURRENT_CLAIM_COUNT)
        ],
    )
    claimed_indices = _claimed_indices(responses, "claimed")
    empty_count = _outcome_count(responses, "empty")
    if len(claimed_indices) != 1 or empty_count != CONCURRENT_CLAIM_COUNT - 1:
        raise LeaseScenarioFailure(
            "broker concurrent claim expected 1 claimed/9 empty, got: "
            f"{responses!r}"
        )
    message = required_object(
        responses[claimed_indices[0]].body,
        "message",
        "broker concurrent claim",
    )
    meta = required_object(message, "meta", "broker concurrent claim")
    message_id = required_positive_int(message, "message_id", "broker concurrent claim")
    completion = {
        "worker_id": required_string(meta, "worker_id", "broker concurrent claim"),
        "lease_id": required_string(meta, "lease_id", "broker concurrent claim"),
        "status": "published",
        "result_message": "published",
        "next_attempt_unix_ms": 0,
    }
    completes = client.post_many(
        f"/v1/broker/outbox/{message_id}/complete",
        [completion, completion],
    )
    _require_single_success_and_conflict(completes, "broker duplicate complete")


def assert_dag_sibling_complete(
    context: LeaseScenarioContext,
    client: ConcurrentJsonHttpClient,
    base_url: str,
    app_name: str,
) -> None:
    context.setup_workflow(base_url, app_name, ("apply-a", "apply-b"))
    submitted = context.ctl_json(
        "DAG workflow event submit",
        base_url,
        context.tokens.writer,
        "workflow",
        "event",
        "submit",
        "--app",
        app_name,
        "--channel",
        "prod",
        "--event-id",
        f"{app_name}-event",
        "--event-kind",
        "release_apply_requested",
        "--release-revision",
        "1",
    )
    run = required_object(submitted, "run", "DAG workflow event submit")
    run_id = required_positive_int(run, "run_id", "DAG workflow event submit")
    claims = [
        client.post(
            "/v1/workers/claim",
            {"worker_id": worker_id, "task_kind": "apply_release"},
        )
        for worker_id in ("dag-worker-a", "dag-worker-b")
    ]
    for response in claims:
        require_status(response, 200, "DAG sibling claim")
    leases = [
        required_object(response.body, "lease", "DAG sibling claim")
        for response in claims
    ]
    stage_names = sorted(
        required_string(lease, "stage_name", "DAG sibling claim")
        for lease in leases
    )
    if stage_names != ["apply-a", "apply-b"]:
        raise LeaseScenarioFailure(
            f"DAG sibling claims did not claim both siblings: {claims!r}"
        )
    requests = [
        JsonPostRequest(
            path=(
                "/v1/workers/leases/"
                f"{required_string(lease, 'lease_id', 'DAG sibling claim')}/complete"
            ),
            body={
                "worker_id": worker_id,
                "status": "succeeded",
                "result_message": f"{worker_id} done",
                "result_payload": None,
            },
        )
        for lease, worker_id in zip(
            leases,
            ("dag-worker-a", "dag-worker-b"),
            strict=True,
        )
    ]
    completes = client.post_requests(requests)
    if any(response.status != 200 for response in completes):
        raise LeaseScenarioFailure(f"DAG sibling completes failed: {completes!r}")

    viewed = context.ctl_json(
        "DAG workflow run view",
        base_url,
        context.tokens.reader,
        "workflow",
        "run",
        "--app",
        app_name,
        "--channel",
        "prod",
        "--run-id",
        str(run_id),
    )
    viewed_run = required_object(viewed, "run", "DAG workflow run view")
    meta = required_object(viewed_run, "meta", "DAG workflow run view")
    if meta.get("status") != "completed":
        raise LeaseScenarioFailure(
            f"DAG sibling completes left run status={meta.get('status')!r}"
        )


def require_status(response: JsonResponse, expected: int, context: str) -> None:
    if response.status != expected:
        raise LeaseScenarioFailure(
            f"{context} failed: status={response.status} body={response.body!r}"
        )


def required_object(
    payload: dict[str, object],
    field: str,
    context: str,
) -> dict[str, object]:
    value = payload.get(field)
    if type(value) is not dict:
        raise LeaseScenarioFailure(
            f"{context} response field {field!r} must be an object: {value!r}"
        )
    return value


def required_string(
    payload: dict[str, object],
    field: str,
    context: str,
) -> str:
    value = payload.get(field)
    if not isinstance(value, str) or not value:
        raise LeaseScenarioFailure(
            f"{context} response field {field!r} must be a non-empty string: {value!r}"
        )
    return value


def required_positive_int(
    payload: dict[str, object],
    field: str,
    context: str,
) -> int:
    value = payload.get(field)
    if type(value) is not int or value < 1:
        raise LeaseScenarioFailure(
            f"{context} response field {field!r} must be a positive integer: {value!r}"
        )
    return value


def _claimed_indices(responses: list[JsonResponse], outcome: str) -> list[int]:
    return [
        index
        for index, response in enumerate(responses)
        if response.status == 200 and response.body.get("outcome") == outcome
    ]


def _outcome_count(responses: list[JsonResponse], outcome: str) -> int:
    return len(_claimed_indices(responses, outcome))


def _require_single_success_and_conflict(
    responses: list[JsonResponse],
    context: str,
) -> None:
    if sorted(response.status for response in responses) != [200, 409]:
        raise LeaseScenarioFailure(
            f"{context} expected 1 success/1 conflict, got: {responses!r}"
        )
