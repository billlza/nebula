"""Check shell worker receipts and the persisted results read back from the service."""

from __future__ import annotations

from typing import Any


def require_shell_run(
    run: dict[str, Any],
    *,
    run_id: int,
    event_id: str,
    stage_name: str,
    worker_id: str,
    host: str,
    exit_code: int,
    stdout: str,
    stderr: str,
) -> None:
    """Require actual process results on POSIX and the exact Windows preview rejection."""
    if host not in ("posix", "nt"):
        raise AssertionError(f"unknown shell worker host: {host}")
    if (
        type(run_id) is not int
        or run_id < 1
        or type(run.get("run_id")) is not int
        or run["run_id"] != run_id
    ):
        raise AssertionError("worker receipt did not match the submitted run")
    if run.get("event_id") != event_id:
        raise AssertionError("worker receipt did not match the submitted event")

    meta = run["meta"]
    approval, task = meta["stages"]
    if (
        approval["stage_name"] != "approval"
        or approval["kind"] != "approval_gate"
        or approval["status"] != "completed"
    ):
        raise AssertionError("shell task was not preceded by a completed approval")
    if (
        task["stage_name"] != stage_name
        or task["kind"] != "leased_task"
        or task["task_kind"] != "shell_command"
        or not isinstance(task["lease_id"], str)
        or not task["lease_id"].strip()
        or type(task["attempt"]) is not int
        or task["attempt"] != 1
        or task["meta"]["worker_id"] != worker_id
    ):
        raise AssertionError("unexpected shell lease or worker")

    status = "failed" if host == "nt" or exit_code else "completed"
    if meta["status"] != status or task["status"] != status:
        raise AssertionError(f"expected both workflow and shell stage to be {status}")
    payload = task["meta"]["result_payload"]
    if host == "nt":
        # docs/support_matrix.md restricts process execution to macOS and Linux.
        reason = "std::process is not supported on Windows in this preview"
        if task["meta"]["result_message"] != reason or payload != {
            "kind": "shell_task_error",
            "message": reason,
        }:
            raise AssertionError(
                "Windows did not persist the unsupported-process error"
            )
        return

    if (
        payload["kind"] != "shell_task_result"
        or type(payload["exit_code"]) is not int
        or payload["exit_code"] != exit_code
        or type(payload["signal"]) is not int
        or payload["signal"] != 0
        or payload["timed_out"] is not False
        or payload["stdout"] != stdout
        or payload["stderr"] != stderr
    ):
        raise AssertionError(f"unexpected process result for {event_id}: {payload!r}")
