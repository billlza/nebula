"""Exercise guarded first decisions through separate control-plane processes."""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from release_activity import request, running
from release_control_plane_workspace import http_request


def release_path(app: str) -> str:
    return f"/v1/releases/{app}/stable"


def exchange(port, token, method, path, fields=None, tag=None):
    headers = {"Authorization": "Bearer " + token} if token else {}
    if tag is not None:
        headers["If-Match"] = tag
    data = None
    if fields is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(fields).encode()
    return http_request(
        "127.0.0.1",
        port,
        method,
        path,
        body=data,
        headers=headers,
        max_response_bytes=65536,
    )


def review(port, token, app="nebula", *, expected=200, change=None, tag=None):
    status, body, headers = exchange(
        port,
        token,
        "GET" if change is None else "POST",
        release_path(app) + "/review",
        change,
        tag,
    )
    if status != expected or "PRIVATE_" in body or (token and token in body):
        raise AssertionError(
            f"review status={status}, expected={expected}, or private data exposed"
        )
    if status != 200:
        return None
    assert ("cache-control", "no-store") in [(k.lower(), v) for k, v in headers]
    value = json.loads(body)
    assert set(value) == {"schema", "app", "channel", "entry", "can_decide", "unix_ms"}
    assert value["schema"] == "nebula.release.review.v1"
    assert value["app"] == app and value["channel"] == "stable"
    assert type(value["can_decide"]) is bool
    assert type(value["unix_ms"]) is int and value["unix_ms"] > 0
    if value["entry"] is not None:
        assert set(value["entry"]) == {
            "revision_id",
            "version",
            "config_revision",
            "updated_unix_ms",
            "decision",
        }
    return value


def publish(port, token, app, revision):
    status, _, _ = exchange(
        port,
        token,
        "PUT",
        release_path(app),
        {
            "version": f"4.{revision}.0",
            "config_revision": 0,
            "description": "PRIVATE_release",
        },
        f'"{revision - 1}"' if revision > 1 else None,
    )
    assert status == 200, status


def confirmation(page, decision="approved"):
    return {
        "app": page["app"],
        "channel": page["channel"],
        **page["entry"],
        "decision": decision,
        "reason": "checks_verified" if decision == "approved" else "change_risk",
    }


def competing_decisions(ports, token, pending):
    barrier = threading.Barrier(2, timeout=10)

    def submit(port, choice):
        fields = confirmation(pending, choice)
        barrier.wait()
        status, body, _ = exchange(
            port, token, "POST", release_path(pending["app"]) + "/review", fields, '"2"'
        )
        if status == 200:
            assert json.loads(body)["entry"]["decision"] == choice
        return status, choice

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, ports, ["approved", "rejected"]))
    assert sorted(status for status, _ in results) == [200, 409], results
    return next(choice for status, choice in results if status == 200)


def exercise_review(service, env, port, app):
    reader, writer, admin = (env[f"APP_{k}_TOKEN"] for k in ("READ", "WRITE", "ADMIN"))
    assert review(port, reader, app)["entry"] is None
    publish(port, writer, app, 1)
    read = review(port, reader, app)
    assert not read["can_decide"] and read["entry"]["decision"] == "pending"
    assert not review(port, writer, app)["can_decide"]
    pending = review(port, admin, app)
    assert pending["can_decide"] and pending["entry"] == read["entry"]
    fields = confirmation(pending)
    for token, code in [("", 401), (reader, 403), (writer, 403)]:
        review(port, token, app, change=fields, tag='"1"', expected=code)
    review(port, admin, app, change=fields, expected=428)
    review(port, admin, app, change=fields, tag="*", expected=409)
    for override in [
        {"app": "other"},
        {"channel": "other"},
        {"decision": "pending"},
        {"reason": "change_risk"},
        {"reason": "a" * 4096},
    ]:
        review(port, admin, app, change=fields | override, tag='"1"', expected=400)
    for override in [
        {"version": "another-build"},
        {"updated_unix_ms": 0},
        {"config_revision": 1},
    ]:
        review(port, admin, app, change=fields | override, tag='"1"', expected=409)
    assert review(port, admin, app)["entry"] == pending["entry"]
    publish(port, writer, app, 2)
    review(port, admin, app, change=fields, tag='"1"', expected=409)
    second = review(port, admin, app)
    assert second["entry"]["revision_id"] == 2
    with running(service, env) as other:
        choice = competing_decisions([port, other], admin, second)
        assert review(other, reader, app)["entry"]["decision"] == choice
    review(
        port, admin, app, change=confirmation(second, choice), tag='"2"', expected=409
    )
    events = request(port, reader, app=app)["events"]
    assert [
        e["release_revision_id"]
        for e in events
        if e["event_kind"] == "approval_decided"
    ] == [2]
    publish(port, writer, app, 3)
    pending = review(port, admin, app)
    closed = review(
        port, admin, app, change=confirmation(pending, "rejected"), tag='"3"'
    )
    assert closed["entry"]["decision"] == "rejected"
    assert review(port, reader, app)["entry"] == closed["entry"]
    print("release-review-first-decision-ok")


def sqlite_env(root: Path):
    scope = root / "review-scope.json"
    scope.write_text(
        json.dumps(
            {
                "bindings": [
                    {
                        "subject": role,
                        "app_scope": ["nebula"],
                        "channel_scope": ["stable"],
                    }
                    for role in ("reader", "writer", "admin")
                ]
            }
        ),
        encoding="utf-8",
    )
    return {
        "APP_DATA_BACKEND": "sqlite",
        "APP_STATE_DIR": str((root / "review-state").resolve()),
        "APP_AUTH_REQUIRED": "1",
        "APP_AUTH_SCOPE_FILE": str(scope.resolve()),
        **{
            f"APP_{role}_TOKEN": secrets.token_hex(22)
            for role in ("READ", "WRITE", "ADMIN")
        },
    }


def check_sqlite_reviews(service: Path, root: Path):
    env = sqlite_env(root)
    with running(service, env) as port:
        admin = env["APP_ADMIN_TOKEN"]
        review(port, admin, "other", expected=403)
        review(port, admin, "other", expected=403, change={}, tag='"1"')
        exercise_review(service, env, port, "nebula")
    db = Path(env["APP_STATE_DIR"]) / "release-control-plane.db"
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT count(*) FROM approval_decisions").fetchone() == (
            2,
        )
        plan = conn.execute(
            "EXPLAIN QUERY PLAN SELECT decision FROM approval_decisions WHERE app=? AND channel=? AND release_revision_id=? ORDER BY decision_id DESC LIMIT 1",
            ("nebula", "stable", 3),
        ).fetchall()
        assert any("approval_revision_latest" in row[-1] for row in plan)
    return env


def check_sqlite_lock_wait(service: Path, root: Path) -> None:
    # Hold the writer independently. The service must return an error before
    # the monitor times out, preserve the pending release and remain responsive.
    env = sqlite_env(root)
    db = Path(env["APP_STATE_DIR"]) / "release-control-plane.db"
    admin, reader = env["APP_ADMIN_TOKEN"], env["APP_READ_TOKEN"]
    with running(service, env) as port:
        publish(port, env["APP_WRITE_TOKEN"], "nebula", 1)
        pending = review(port, admin)
        fields = confirmation(pending)
        with closing(sqlite3.connect(db)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            try:
                start = time.monotonic()
                review(port, admin, change=fields, tag='"1"', expected=500)
                assert time.monotonic() - start < 4
                for path in ("/healthz", "/readyz"):
                    assert exchange(port, "", "GET", path)[0] == 200
                assert review(port, reader)["entry"] == pending["entry"]
                assert len(request(port, reader)["events"]) == 1
            finally:
                writer.rollback()
        receipt = review(port, admin, change=fields, tag='"1"')
        assert receipt["entry"]["decision"] == "approved"
        assert len(request(port, reader)["events"]) == 2
    print("release-review-lock-wait-ok")
