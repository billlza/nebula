"""Release activity projection checks on an isolated, prebuilt service."""

from __future__ import annotations

import json
import secrets
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path

from release_control_plane_workspace import (
    http_request,
    start_prebuilt_service,
    terminate_process,
    wait_until_health_ok,
)


def request(
    port: int,
    token: str,
    cursor: str = "latest",
    *,
    expected: int = 200,
    app: str = "nebula",
    channel: str = "stable",
    method: str = "GET",
) -> dict:
    path = f"/v1/releases/{app}/{channel}/activity/{cursor}"
    headers = {"Authorization": "Bearer " + token} if token else {}
    status, body, response_headers = http_request(
        "127.0.0.1", port, method, path, headers=headers, max_response_bytes=65536
    )
    if status != expected or "PRIVATE_" in body:
        raise AssertionError(
            f"activity response status={status}, expected={expected}, or private data exposed"
        )
    if status != 200:
        return {}
    assert ("cache-control", "no-store") in [
        (k.lower(), v) for k, v in response_headers
    ]
    page = json.loads(body)
    assert set(page) == {"app", "channel", "events", "has_more", "unix_ms", "schema"}
    assert page["schema"] == "nebula.release.activity.v1"
    assert (page["app"], page["channel"]) == (app, channel)
    assert type(page["unix_ms"]) is int and page["unix_ms"] > 0
    assert type(page["has_more"]) is bool and len(page["events"]) <= 100
    for event in page["events"]:
        assert set(event) == {
            "event_id",
            "event_kind",
            "release_revision_id",
            "apply_run_id",
            "unix_ms",
        }
    return page


@contextmanager
def running(service: Path, env: dict[str, str]):
    proc, output, port = start_prebuilt_service(service, env)
    try:
        wait_until_health_ok(proc, output, port)
        yield port
    finally:
        terminate_process(proc, output)


def insert_events(db: Path, count: int) -> None:
    # Populate only the test database. Interleave another channel and a large
    # private payload so that unscoped paging and full-row responses are visible.
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.executemany(
            "INSERT INTO audit_events(app,channel,event_kind,actor,release_revision_id,"
            "apply_run_id,message,payload,unix_ms) VALUES (?,?,?,?,?,?,?,?,?)",
            [
                (
                    "nebula",
                    "other" if i % 2 else "stable",
                    "release_upserted",
                    "PRIVATE_actor",
                    i + 1,
                    0,
                    "PRIVATE_message",
                    json.dumps({"PRIVATE_data": "x" * 1024}),
                    100000 + i,
                )
                for i in range(count)
            ],
        )
        plan = connection.execute(
            "EXPLAIN QUERY PLAN SELECT event_id,event_kind,release_revision_id,apply_run_id,unix_ms "
            "FROM audit_events WHERE app=? AND channel=? AND event_id<? ORDER BY event_id DESC LIMIT 101",
            ("nebula", "stable", 300),
        ).fetchall()
        assert any(
            "SEARCH" in row[-1] and "audit_activity_scope" in row[-1] for row in plan
        ), plan
        assert all("TEMP B-TREE" not in row[-1] for row in plan), plan


def check_sqlite_activity(service: Path, root: Path, repo: Path) -> None:
    state = root / "state" / "sqlite"
    db = state / "release-control-plane.db"
    assert db.is_file()
    scope = root / "scope.json"
    scope.write_text(
        json.dumps(
            {
                "bindings": [
                    {
                        "subject": "reader",
                        "app_scope": ["nebula"],
                        "channel_scope": ["stable"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    token = secrets.token_hex(22)
    env = {
        "APP_STATE_DIR": str(state),
        "APP_AUTH_REQUIRED": "1",
        "APP_READ_TOKEN": token,
        "APP_ADMIN_TOKEN": secrets.token_hex(22),
        "APP_WRITE_TOKEN": secrets.token_hex(22),
        "APP_AUTH_SCOPE_FILE": str(scope.resolve()),
    }
    with running(service, env) as port:
        assert request(port, token)["events"] == []
        request(port, "", expected=401)
        request(port, "unknown", expected=401)
        request(port, token, channel="other", expected=403)
        request(port, token, app="other", expected=403)
        request(port, token, method="POST", expected=405)
        for cursor in (
            "0",
            "-1",
            "01",
            "1.2",
            "true",
            "9223372036854775808",
            "9" * 100,
        ):
            request(port, token, cursor, expected=400)
    insert_events(db, 402)
    with running(service, env) as port:
        page = request(port, token)
        assert page["has_more"] and len(page["events"]) == 100
        first = [item["event_id"] for item in page["events"]]
        assert first == list(range(401, 201, -2))
        if sys.platform == "darwin":
            subprocess.run(
                [
                    "bash",
                    str(
                        repo
                        / "examples/release_control_plane_workspace/console/check.sh"
                    ),
                    str(port),
                    str(root.resolve()),
                ],
                input=token,
                text=True,
                check=True,
                timeout=180,
            )
    insert_events(db, 1)
    with running(service, env) as port:
        assert request(port, token)["events"][0]["event_id"] == 403
        older = request(port, token, str(first[-1]))
        assert older["has_more"] and len(older["events"]) == 100
        last = request(port, token, str(older["events"][-1]["event_id"]))
        assert not last["has_more"]
        ids = first + [item["event_id"] for item in older["events"] + last["events"]]
        assert ids == list(range(401, 0, -2))
        assert request(port, token, "1")["events"] == []
    print("release-activity-restart-pagination-ok")
