"""Only for the socket-only disposable cluster created by test_postgres_contracts.py."""

from __future__ import annotations

import os
import secrets
import subprocess
import time
from pathlib import Path

from release_control_plane_recovery import KEY, OPS, Plane
from release_control_plane_workspace import write_private_text

LOGINS = (
    "writer_one",
    "writer_two",
    "writer_restore",
    "observer_one",
    "observer_two",
    "observer_restore",
)


def prepare_logins(data: Path) -> None:
    path = data / "pg_hba.conf"
    path.write_text(
        "local plane_test,plane_restored "
        + ",".join(LOGINS)
        + " scram-sha-256\n"
        + path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )


class Cluster:
    def __init__(self, root: Path, pg_bin: Path):
        self.root = root
        self.pg_bin = pg_bin
        self.secrets = {role: secrets.token_hex(24) for role in LOGINS}
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        self.env.update(
            PGHOST=str(root),
            PGPORT="5432",
            PGCONNECT_TIMEOUT="3",
            PGDATABASE="plane_test",
        )

    def command(self, role: str = "") -> tuple[list[Path | str], dict[str, str]]:
        env = self.env.copy()
        if role:
            env.update(PGUSER=role, PGPASSWORD=self.secrets[role])
        return [self.pg_bin / "psql", "-X", "-qAtw", "-v", "ON_ERROR_STOP=1"], env

    def sql(
        self,
        statement: str,
        role: str = "",
        *,
        database: str = "plane_test",
        error: str = "",
    ) -> str:
        cmd, env = self.command(role)
        result = subprocess.run(
            cmd,
            env=dict(env, PGDATABASE=database),
            input=statement,
            capture_output=True,
            text=True,
            check=False,
            timeout=12,
        )
        if error:
            if result.returncode == 0 or error not in result.stderr:
                raise AssertionError(f"expected database rejection: {error}")
        elif result.returncode:
            diagnostic = result.stderr
            for password in self.secrets.values():
                diagnostic = diagnostic.replace(password, "[redacted]")
            raise AssertionError(diagnostic)
        return result.stdout.strip()

    def settings(self, role: str = "", database: str = "plane_test") -> dict[str, str]:
        path = self.root / f"{database}-{role or 'owner'}.dsn"
        dsn = f"host={self.root} port=5432 dbname={database} connect_timeout=3"
        dsn += (
            f" user={role} password={self.secrets[role]}"
            if role
            else " options='-c role=plane_owner'"
        )
        write_private_text(path, dsn)
        return {
            "APP_DATA_BACKEND": "postgres",
            "APP_POSTGRES_PREVIEW": "1",
            "APP_POSTGRES_DSN_FILE": str(path),
        }

    def provision(self) -> None:
        self.sql(
            "CREATE ROLE plane_owner NOLOGIN; CREATE ROLE plane_writer NOLOGIN; CREATE ROLE plane_observer NOLOGIN; CREATE DATABASE plane_test OWNER plane_owner;",
            database="postgres",
        )
        for login, password in self.secrets.items():
            group = "plane_writer" if login.startswith("writer") else "plane_observer"
            self.sql(
                f"CREATE ROLE {login} LOGIN IN ROLE {group} PASSWORD '{password}';"
                f"ALTER ROLE {login} SET statement_timeout='5s';"
                f"ALTER ROLE {login} SET idle_in_transaction_session_timeout='15s';"
            )
        self.sql(
            "REVOKE TEMP ON DATABASE plane_test FROM PUBLIC; REVOKE CREATE ON SCHEMA public FROM PUBLIC;"
        )

    def install(self, database: str) -> None:
        self.sql(
            "SET ROLE plane_owner;\n"
            + (OPS / "writer_fence.sql").read_text(encoding="utf-8"),
            database=database,
        )

    def control(self, action: str) -> None:
        subprocess.run(
            [
                self.pg_bin / "pg_ctl",
                "-D",
                self.root / "data",
                "-w",
                "-m",
                "fast",
                "-t",
                "30",
                "-l",
                self.root / "server.log",
                "-o",
                f"-k {self.root} -c listen_addresses='' -p 5432",
                action,
            ],
            env=self.env,
            check=True,
            timeout=45,
        )


def locked_handover(db: Cluster) -> None:
    cmd, env = db.command("writer_one")
    # Keep a real uncommitted write across expiry. Poll pg_stat_activity for
    # its lock-bearing transaction before attempting a bounded promotion.
    with subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    ) as writer:
        assert writer.stdin is not None
        try:
            writer.stdin.write(
                "BEGIN; SELECT plane_guard.attach(1); UPDATE config_entries SET revision_id=999;\n"
            )
            writer.stdin.flush()
            deadline = time.monotonic() + 10
            while True:
                if writer.poll() is not None or time.monotonic() >= deadline:
                    raise AssertionError("writer did not enter a locked transaction")
                state = db.sql(
                    "SELECT state FROM pg_stat_activity WHERE usename='writer_one' AND state LIKE 'idle in transaction%'"
                )
                if state == "idle in transaction":
                    break
                time.sleep(0.05)
            db.sql(
                "SELECT pg_sleep(greatest(0,extract(epoch FROM expires-clock_timestamp()))::float8 + 0.05) FROM plane_guard.authority"
            )
            db.sql(
                "SET lock_timeout='300ms'; SET ROLE plane_owner; SELECT plane_guard.nominate(1,'writer_two','observer_two',60)",
                error="lock timeout",
            )
            writer.communicate("ROLLBACK;\n", timeout=5)
            assert writer.returncode == 0
        finally:
            if writer.poll() is None:
                writer.kill()
                writer.wait(timeout=5)


def restore(db: Cluster, plane: Plane, entry: dict) -> None:
    expected = entry["revision_id"]
    dump = db.root / "state.pgcustom"
    subprocess.run(
        [
            db.pg_bin / "pg_dump",
            "--format=custom",
            "--no-owner",
            "--no-privileges",
            "--data-only",
            "--schema=public",
            "--exclude-table-data=public.__nebula_schema_migrations",
            "--file",
            dump,
            "plane_test",
        ],
        env=db.env,
        check=True,
        timeout=30,
    )
    db.sql("CREATE DATABASE plane_restored OWNER plane_owner", database="postgres")
    db.sql(
        "REVOKE TEMP ON DATABASE plane_restored FROM PUBLIC; REVOKE CREATE ON SCHEMA public FROM PUBLIC;",
        database="plane_restored",
    )
    with plane.serve(
        db.root / "bootstrap-restored", **db.settings(database="plane_restored")
    ) as port:
        plane.request(port)
    subprocess.run(
        [
            db.pg_bin / "pg_restore",
            "--exit-on-error",
            "--single-transaction",
            "--no-owner",
            "--no-privileges",
            "--role=plane_owner",
            "--dbname=plane_restored",
            dump,
        ],
        env=db.env,
        check=True,
        timeout=30,
    )
    db.install("plane_restored")
    assert db.sql(
        "SELECT revision_id FROM config_entries", database="plane_restored"
    ) == str(expected)
    assert (
        db.sql(
            "SELECT count(*) FROM plane_guard.appointments", database="plane_restored"
        )
        == "0"
    )
    assert db.sql(
        "SELECT count(*) FROM config_revisions", database="plane_restored"
    ) == str(expected)

    with plane.serve(
        db.root / "restore",
        APP_WRITER_EPOCH="1",
        **db.settings("writer_restore", "plane_restored"),
    ) as replacement:
        plane.request(replacement, expected=503)
        db.sql(
            "SET ROLE plane_owner; SELECT plane_guard.nominate(0,'writer_restore','observer_restore')",
            database="plane_restored",
        )
        assert (
            db.sql(
                "SELECT plane_guard.renew(1,500)",
                "observer_restore",
                database="plane_restored",
            )
            == "renewed"
        )
        plane.check(replacement, entry)
        next_entry = plane.request(
            replacement, KEY, role="write", put=True, revision=expected
        )["entry"]
        assert next_entry["revision_id"] == expected + 1
        plane.check(replacement, next_entry)


def exercise_fence(binary: Path, pg_bin: Path, root: Path) -> None:
    db = Cluster(root, pg_bin)
    db.provision()
    plane = Plane(str(binary), root)
    with plane.serve(root / "bootstrap", **db.settings()) as port:
        plane.request(port)
    db.install("plane_test")
    a = db.settings("writer_one")
    b = db.settings("writer_two")
    with (
        plane.serve(root / "one", APP_WRITER_EPOCH="1", **a) as first,
        plane.serve(root / "two", APP_WRITER_EPOCH="2", **b) as second,
    ):
        for port in (first, second):
            plane.request(port, expected=503)
        # Separate principals for the application, observer and operator.
        db.sql("SELECT plane_guard.renew(1,1)", "writer_one", error="permission denied")
        db.sql(
            "UPDATE plane_guard.authority SET epoch=0",
            "writer_one",
            error="permission denied",
        )
        db.sql("DELETE FROM config_entries", "observer_one", error="permission denied")
        assert (
            db.sql(
                "SET ROLE plane_owner; SELECT plane_guard.nominate(0,'writer_one','observer_one',8)"
            )
            == "1"
        )
        plane.request(first, expected=503)
        db.sql("SELECT plane_guard.renew(1,1)", "observer_two", error="no rows")
        assert db.sql("SELECT plane_guard.renew(1,100)", "observer_one") == "renewed"
        expiry = db.sql("SELECT expires FROM plane_guard.authority")
        assert db.sql("SELECT plane_guard.renew(1,100)", "observer_one") == "unchanged"
        assert expiry == db.sql("SELECT expires FROM plane_guard.authority")
        db.sql("SELECT plane_guard.renew(1,99)", "observer_one", error="stale watchdog")
        db.sql(
            "SET ROLE plane_owner; SELECT plane_guard.nominate(1,'writer_two','observer_two')",
            error="still live",
        )
        db.sql(
            "SELECT plane_guard.attach(1); DELETE FROM config_entries",
            "writer_two",
            error="writer inactive",
        )
        first_entry = plane.request(first, KEY, role="write", put=True)["entry"]
        plane.check(first, first_entry)
        plane.request(second, KEY, 503, role="write", put=True, revision=1)
        locked_handover(db)
        plane.request(first, "/healthz")
        plane.request(first, expected=503)
        db.sql(
            "SELECT plane_guard.renew(1,101)",
            "observer_one",
            error="expired appointment",
        )
        db.sql(
            "SET ROLE plane_owner; SELECT plane_guard.nominate(0,'writer_two','observer_two')",
            error="epoch mismatch",
        )
        assert (
            db.sql(
                "SET ROLE plane_owner; SELECT plane_guard.nominate(1,'writer_two','observer_two',60)"
            )
            == "2"
        )
        assert db.sql("SELECT plane_guard.renew(2,200)", "observer_two") == "renewed"
        db.sql(
            "SELECT plane_guard.attach(2); UPDATE config_entries SET revision_id=999",
            "writer_one",
            error="writer inactive",
        )
        plane.request(first, KEY, 503, role="write", put=True, revision=1)
        plane.check(second, first_entry)
        entry = plane.request(second, KEY, role="write", put=True, revision=1)["entry"]
        assert entry["revision_id"] == 2
        plane.check(second, entry)
        db.sql(
            "SET ROLE plane_owner; ALTER TABLE audit_events DISABLE TRIGGER require_writer"
        )
        plane.request(second, expected=503)
        plane.request(second, KEY, 503, role="write", put=True, revision=2)
        db.sql(
            "SELECT plane_guard.renew(2,201)",
            "observer_two",
            error="incomplete writer fence",
        )
        db.sql(
            "SET ROLE plane_owner; ALTER TABLE audit_events ENABLE TRIGGER require_writer"
        )
        db.control("stop")
        plane.request(second, "/healthz")
        plane.request(second, expected=503)
        plane.request(second, KEY, 503, role="write", put=True, revision=2)
        assert not (root / "two/release-control-plane.db").exists()
        db.control("start")
        assert (
            db.sql(
                "SELECT current_setting('listen_addresses') = '' AND inet_server_addr() IS NULL"
            )
            == "t"
        )
        plane.request(second, "/healthz")
        plane.request(second, expected=503)
        db.sql(
            "SELECT plane_guard.renew(2,201)",
            "observer_two",
            error="expired appointment",
        )
        db.sql(
            "SET ROLE plane_owner; SELECT plane_guard.nominate(2,'writer_one','observer_one')",
            error="duplicate key",
        )
    restore(db, plane, entry)
    print("release-writer-fence-ok", flush=True)
