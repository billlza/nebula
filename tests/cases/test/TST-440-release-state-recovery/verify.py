from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(os.environ["NEBULA_TESTS_ROOT"]) / "lib"))
from release_control_plane_recovery import KEY, OPS, Plane

DB = "release-control-plane.db"


def digest(path: Path) -> str:
    return hashlib.sha256((path / DB).read_bytes()).hexdigest()


def transfer(
    source: Path, target: Path, pin: str | None = None, error: str = ""
) -> str:
    command = [sys.executable, "-IB", "-W", "error", OPS / "sqlite_recovery.py"]
    command += ["backup" if pin is None else "restore", source, target]
    if pin is not None:
        command += ["--sha256", pin]
    existed = target.exists()
    r = subprocess.run(command, check=False, capture_output=True, text=True, timeout=15)
    if error:
        assert r.returncode == 1 and error in r.stderr and not r.stdout, r.stderr
        assert existed == target.exists()
    else:
        assert r.returncode == 0 and r.stdout.strip() == digest(target), r.stderr
        assert not (target / DB).stat().st_mode & 0o077
    assert not list(target.parent.glob(".checkpoint-*"))
    return r.stdout.strip()


def reject_damaged(root: Path, good: Path, pin: str) -> None:
    target = root / "rejected"
    for label, sql, message in (
        (
            "wrong-history",
            "UPDATE __nebula_schema_migrations SET name='other' WHERE version=6",
            "migration history",
        ),
        (
            "altered-content",
            "UPDATE config_entries SET description='changed'",
            "inconsistent head",
        ),
        ("lost-history", "DELETE FROM config_revisions", "missing revision history"),
        (
            "missing-table",
            "DROP TABLE workflow_stage_runs",
            "unexpected database schema",
        ),
    ):
        copy = root / label
        shutil.copytree(good, copy)
        with closing(sqlite3.connect(copy / DB)) as conn, conn:
            conn.execute(sql)
        transfer(copy, target, digest(copy), message)
    damaged = root / "truncated"
    damaged.mkdir()
    (damaged / DB).write_bytes((good / DB).read_bytes()[:512])
    transfer(damaged, target, pin, "pin mismatch")
    transfer(damaged, target, digest(damaged), "SQLite recovery failed")
    (damaged / DB).unlink()
    (damaged / DB).symlink_to(good / DB)
    transfer(damaged, target, pin, "regular database")
    (good / (DB + "-wal")).write_bytes(b"stale")
    transfer(good, target, pin, "unexpected database sidecar")
    assert digest(good) == pin


def exercise(root: Path) -> None:
    plane = Plane(os.environ["NEBULA_BINARY"], root)
    live, old, good, restored = (
        root / name for name in ("live", "old", "good", "restored")
    )
    with plane.serve(live) as port:
        first = plane.request(port, KEY, role="write", put=True)["entry"]
        assert first["revision_id"] == 1
        old_pin = transfer(live, old)
        with closing(sqlite3.connect(live / DB)) as reader:
            assert reader.execute("PRAGMA journal_mode").fetchone() == ("wal",)
            reader.execute("BEGIN")
            assert reader.execute(
                "SELECT revision_id FROM config_entries"
            ).fetchone() == (1,)
            second = plane.request(port, KEY, role="write", put=True, revision=1)[
                "entry"
            ]
            assert second["revision_id"] == 2 and not second["value"]["bool_value"]
            assert (live / (DB + "-wal")).stat().st_size > 32
            assert reader.execute(
                "SELECT revision_id FROM config_entries"
            ).fetchone() == (1,)
            pin = transfer(live, good)
            assert pin != old_pin
            transfer(old, restored, pin, "pin mismatch")
            transfer(good, live, pin, "destination already exists")
            assert transfer(good, restored, pin) == pin
            transfer(old, restored, old_pin, "destination already exists")
            assert digest(restored) == pin
        plane.check(port, second)
    # Losing the primary and the newest copy must not cause implicit rollback.
    (live / DB).write_bytes(b"lost primary")
    transfer(live, root / "bad-backup", error="SQLite recovery failed")
    reject_damaged(root, good, pin)
    with plane.serve(restored) as replacement:
        plane.check(replacement, second)
        third = plane.request(replacement, KEY, role="write", put=True, revision=2)[
            "entry"
        ]
        assert third["revision_id"] == 3
    with plane.serve(restored) as restarted:
        plane.check(restarted, third)


with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
    exercise(Path(directory))
print("release-state-recovery-ok")
