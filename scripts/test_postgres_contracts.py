"""Run the live database contracts on one disposable, socket-only PostgreSQL cluster."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# Re-exercise the data plane on a populated database. The second pass must
# observe the first pass's state and still commit its own revision.
CASES = (265, 267, 267, 269, 393)


def run_case(binary: Path, case: int, report: Path, env: dict[str, str]) -> None:
    prefix = f"TST-{case}-"
    result = subprocess.run(
        [
            sys.executable,
            "-W",
            "error",
            "tests/run.py",
            "--suite",
            "test",
            "--filter",
            prefix + "*",
            "--fail-on-skip",
            "--timeout",
            "600",
            "--binary",
            binary,
            "--json-out",
            report,
        ],
        cwd=REPO,
        env=env,
        check=False,
        timeout=1020,
    )
    if not report.is_file():
        raise RuntimeError(
            f"{prefix} runner produced no report, rc={result.returncode}"
        )
    rows = json.loads(report.read_text(encoding="utf-8"))
    if len(rows) != 1 or not rows[0]["id"].startswith(prefix):
        raise RuntimeError(
            f"expected one report for {prefix}, got {[row['id'] for row in rows]}"
        )
    if result.returncode or rows[0]["status"] != "passed":
        row = rows[0]
        print(row["output"], file=sys.stderr)
        raise RuntimeError(
            f"{row['id']} returned {result.returncode}, status={row['status']}"
        )


def exercise_cluster(binary: Path, pg_bin: Path, root: Path) -> None:
    data = root / "data"
    # Never inherit a developer's connection target or credentials.
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PG") and name != "NEBULA_TEST_POSTGRES_DSN"
    }
    dsn = f"host={root} port=5432 dbname=postgres connect_timeout=5"
    control = [pg_bin / "pg_ctl", "-D", data, "-w", "-t", "30"]
    subprocess.run(
        [
            pg_bin / "initdb",
            "-D",
            data,
            "--locale=C",
            "-E",
            "UTF8",
            "--auth-host=reject",
            "--auth-local=peer",
        ],
        env=env,
        check=True,
        timeout=60,
    )
    sys.path.insert(0, str(REPO / "tests/lib"))
    from release_control_plane_postgres_fence import exercise_fence, prepare_logins

    prepare_logins(data)
    try:
        subprocess.run(
            [
                *control,
                "-o",
                f"-k {root} -c listen_addresses='' -p 5432",
                "-l",
                root / "server.log",
                "start",
            ],
            env=env,
            check=True,
            timeout=45,
        )
        psql = [pg_bin / "psql", dsn, "-X", "-v", "ON_ERROR_STOP=1", "-At", "-c"]
        row = subprocess.check_output(
            [
                *psql,
                (
                    "SELECT current_setting('data_directory'), current_setting('listen_addresses'), "
                    "inet_server_addr() IS NULL"
                ),
            ],
            env=env,
            text=True,
            timeout=15,
        ).strip()
        if row != f"{data.resolve()}||t":
            raise RuntimeError(f"unexpected database directory or listener: {row}")
        exercise_fence(binary, pg_bin, root)
        env["NEBULA_TEST_POSTGRES_DSN"] = dsn
        for index, case in enumerate(CASES):
            run_case(binary, case, root / f"{index}-{case}.json", env)
            if case == 265:
                names = subprocess.check_output(
                    [
                        *psql,
                        (
                            "SELECT relname FROM pg_class WHERE relpersistence = 'p' AND "
                            "relname IN ('__nebula_schema_migrations','nebula_pg_preview_items')"
                        ),
                    ],
                    env=env,
                    text=True,
                    timeout=15,
                )
                if names.strip():
                    raise RuntimeError(f"preview left persistent relations: {names}")
    finally:
        if (data / "postmaster.pid").exists():
            subprocess.run(
                [*control, "-m", "fast", "stop"], env=env, check=True, timeout=45
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--pg-bin", type=Path, required=True)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    pg_bin = args.pg_bin.resolve(strict=True)
    for program in (binary, pg_bin / "pg_ctl", pg_bin / "initdb", pg_bin / "psql"):
        if not program.is_file() or not os.access(program, os.X_OK):
            parser.error(f"missing executable: {program}")
    root = Path(tempfile.mkdtemp(prefix="nebula-pg-", dir="/tmp")).resolve()
    try:
        exercise_cluster(binary, pg_bin, root)
    finally:
        if (root / "data/postmaster.pid").exists():
            print(f"PostgreSQL may still be running, retained {root}", file=sys.stderr)
        else:
            shutil.rmtree(root)


if __name__ == "__main__":
    main()
