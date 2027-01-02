"""Create a self-contained SQLite checkpoint or restore a pinned one into a new directory."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import os
import re
import sqlite3
import stat
import tempfile
import time
from pathlib import Path

DATABASE = "release-control-plane.db"
TABLES = (
    "release_states",
    "approval_decisions",
    "apply_runs",
    "audit_events",
    "config_entries",
    "config_revisions",
    "release_revisions",
    "workflow_definitions",
    "workflow_runs",
    "workflow_stage_runs",
    "workflow_event_receipts",
    "schedule_definitions",
    "broker_outbox_messages",
    "workflow_stage_result_payloads",
)
MAX_BYTES = 1024**3
MAX_SECONDS = 120


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def check_time(deadline: float) -> None:
    require(time.monotonic() < deadline, "time budget exhausted")


def check_file(path: Path) -> None:
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_BYTES,
        "expected a nonempty regular database within the size limit",
    )


def validate(path: Path, deadline: float) -> None:
    check_file(path)
    with contextlib.closing(
        sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as conn:
        conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
        conn.execute("PRAGMA trusted_schema=OFF")
        require(
            conn.execute("PRAGMA integrity_check(1)").fetchone() == ("ok",),
            "integrity check failed",
        )
        require(
            conn.execute("PRAGMA foreign_key_check").fetchone() is None,
            "foreign key check failed",
        )
        schema = conn.execute(
            "SELECT type,name FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' LIMIT ?",
            (len(TABLES) + 2,),
        )
        require(
            set(schema)
            == {("table", t) for t in (*TABLES, "__nebula_schema_migrations")},
            "unexpected database schema",
        )
        migrations = conn.execute(
            "SELECT version, name FROM __nebula_schema_migrations ORDER BY version LIMIT ?",
            (len(TABLES) + 1,),
        )
        require(
            list(migrations) == [(i, "create_" + t) for i, t in enumerate(TABLES, 1)],
            "unexpected migration history",
        )
        for current, history, keys in (
            (
                "config_entries",
                "config_revisions",
                "app,channel,key,revision_id,description,kind,string_value,bool_value,int_value,updated_by,updated_unix_ms",
            ),
            (
                "release_states",
                "release_revisions",
                "app,channel,revision_id,version,config_revision,description,updated_by,updated_unix_ms",
            ),
        ):
            missing = conn.execute(
                f"SELECT 1 FROM {current} LEFT JOIN {history} AS h USING ({keys}) "
                "WHERE h.revision_id IS NULL LIMIT 1"
            )
            require(
                missing.fetchone() is None,
                "missing revision history or inconsistent head",
            )
    check_time(deadline)


def checkpoint(source: Path, stage: Path, deadline: float) -> None:
    # Read through SQLite, including committed WAL pages. Do not checkpoint,
    # detach or otherwise rewrite the source from the recovery tool.
    def progress(_status: int, _remaining: int, pages: int) -> None:
        check_time(deadline)
        require(pages * page_size <= MAX_BYTES, "checkpoint exceeds size limit")

    with contextlib.closing(
        sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
        with contextlib.closing(sqlite3.connect(stage, timeout=1)) as out:
            db.backup(out, pages=128, progress=progress, sleep=0.05)
            require(
                out.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",),
                "checkpoint requires sidecars",
            )


def copy_and_digest(source: Path, destination: Path | None, deadline: float) -> str:
    digest = hashlib.sha256()
    size = 0
    with contextlib.ExitStack() as stack:
        incoming = stack.enter_context(source.open("rb"))
        out = stack.enter_context(destination.open("xb")) if destination else None
        while chunk := incoming.read(1024 * 1024):
            check_time(deadline)
            size += len(chunk)
            require(size <= MAX_BYTES, "snapshot exceeds size limit")
            digest.update(chunk)
            if out is not None:
                require(out.write(chunk) == len(chunk), "incomplete snapshot copy")
    return digest.hexdigest()


def sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def recover(source: Path, target: Path, pin: str | None) -> str:
    deadline = time.monotonic() + MAX_SECONDS
    source = source.absolute()
    target = target.absolute()
    parent = target.parent.lstat()
    require(
        stat.S_ISDIR(parent.st_mode)
        and parent.st_uid == os.getuid()
        and not parent.st_mode & 0o022,
        "output parent must be an operator-owned directory without shared writes",
    )
    require(stat.S_ISDIR(source.lstat().st_mode), "expected source directory")
    db = source / DATABASE
    check_file(db)
    for suffix in ("-shm", "-wal", "-journal"):
        sidecar = source / (DATABASE + suffix)
        if os.path.lexists(sidecar):
            require(
                pin is None and stat.S_ISREG(sidecar.lstat().st_mode),
                "unexpected database sidecar",
            )
    require(not os.path.lexists(target), "destination already exists")
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".checkpoint-") as temp:
        stage = Path(temp) / DATABASE
        if pin is None:
            checkpoint(db, stage, deadline)
        else:
            require(
                re.fullmatch("[0-9a-f]{64}", pin) is not None, "invalid SHA-256 pin"
            )
            require(
                copy_and_digest(db, stage, deadline) == pin, "snapshot pin mismatch"
            )
        # Validate and re-read the staged bytes, never parse an unpinned restore.
        with stage.open("rb") as handle:
            os.fsync(handle.fileno())
        validate(stage, deadline)
        digest = copy_and_digest(stage, None, deadline)
        require(pin is None or digest == pin, "staged database changed")
        check_time(deadline)
        target.mkdir(mode=0o700)
        os.link(stage, target / DATABASE)
        sync_directory(target)
        sync_directory(target.parent)
    return digest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(required=True)
    for name in ("backup", "restore"):
        mode = modes.add_parser(name)
        mode.add_argument("source", type=Path)
        mode.add_argument("target", type=Path)
        if name == "restore":
            mode.add_argument("--sha256", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        print(recover(args.source, args.target, getattr(args, "sha256", None)))
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"SQLite recovery failed: {exc}\n")


if __name__ == "__main__":
    main()
