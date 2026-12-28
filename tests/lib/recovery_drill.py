"""Record isolated recovery exercises. Never open an operator's database or unit."""

from __future__ import annotations

import argparse
import json
import os
import runpy
import sqlite3
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

LIB = Path(__file__).resolve().parent
Recorder = Callable[[str], None]


def record_drill(
    report: Path, scenario: str, exercise: Callable[[Recorder], None]
) -> None:
    # Create exclusively before starting. An interrupted or failed run must
    # never leave a previous successful report under the requested name.
    fd = os.open(report, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        started = time.monotonic_ns()
        steps = []
        completed = False

        def record(step: str) -> None:
            elapsed = (time.monotonic_ns() - started) // 1_000_000
            steps.append({"step": step, "elapsed_ms": elapsed})

        try:
            exercise(record)
            completed = True
        finally:
            # A partial prefix identifies completed checks, not the cause of
            # failure. Keep logs, PIDs, unit names and paths out of the report.
            result = {
                "schema": "nebula.recovery.drill.v1",
                "scenario": scenario,
                "unix_ms": time.time_ns() // 1_000_000,
                "completed": completed,
                "steps": steps,
            }
            out.write(json.dumps(result, indent=2) + "\n")


def run_systemd(program: Path, report: Path) -> None:
    script = (
        LIB.parent / "cases/test/TST-420-service-memory-pressure/systemd_recovery.py"
    )
    exercise = runpy.run_path(str(script))["exercise"]

    def exercise_units(record: Recorder) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exercise(program, Path(tmp), record)

    record_drill(report, "systemd", exercise_units)


def run_sqlite(service: Path, report: Path) -> None:
    from release_activity import request, running
    from release_control_plane_workspace import http_request
    from release_review import check_sqlite_reviews, review

    def exercise(record: Recorder) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = check_sqlite_reviews(service, root)
            token = env["APP_READ_TOKEN"]
            with running(service, env) as port:
                before = request(port, token)["events"]
                revision = review(port, token)["entry"]
                assert (
                    before
                    and revision["revision_id"] == 3
                    and revision["decision"] == "rejected"
                )
                assert sum(e["event_kind"] == "approval_decided" for e in before) == 2
            record("source_stopped")
            # The service has stopped. Use SQLite's backup API (including
            # committed WAL pages) into a new directory, never a live destination.
            source = Path(env["APP_STATE_DIR"]) / "release-control-plane.db"
            backup = root / "backup.sqlite"
            with (
                closing(
                    sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
                ) as db,
                closing(sqlite3.connect(backup)) as copy,
            ):
                db.backup(copy)
            record("backup")
            restored = root / "restored"
            restored.mkdir()
            database = restored / source.name
            with (
                closing(
                    sqlite3.connect(backup.resolve().as_uri() + "?mode=ro", uri=True)
                ) as copy,
                closing(sqlite3.connect(database)) as target,
            ):
                copy.backup(target)
                assert target.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                assert not target.execute("PRAGMA foreign_key_check").fetchall()
            record("integrity")
            restored_env = dict(env, APP_STATE_DIR=str(restored.resolve()))
            with running(service, restored_env) as port:
                for path, status in [("/healthz", "ok"), ("/readyz", "ready")]:
                    code, body, _ = http_request("127.0.0.1", port, "GET", path)
                    assert code == 200 and json.loads(body)["status"] == status
                record("service_ready")
                assert request(port, token)["events"] == before
                assert review(port, token)["entry"] == revision
                record("readback")
                request(port, "", expected=401)
                review(port, token, "other", expected=403)
                record("permissions")

    record_drill(report, "sqlite", exercise)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=("systemd", "sqlite"))
    parser.add_argument("program", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("assertions are required for drill evidence")
    program = args.program.resolve(strict=True)
    if args.scenario == "systemd":
        if sys.platform != "linux":
            parser.error("systemd drills require an isolated Linux VM")
        run_systemd(program, args.report)
    else:
        # Only the standalone exercise process is affected. In particular,
        # never inherit an operator's Postgres target or side-effect settings.
        for name in tuple(os.environ):
            if name.upper().startswith(("APP_", "NEBULA_", "PG")):
                del os.environ[name]
        sys.path.insert(0, str(LIB))
        run_sqlite(program, args.report)


if __name__ == "__main__":
    main()
