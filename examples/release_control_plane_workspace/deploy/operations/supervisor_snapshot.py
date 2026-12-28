"""Export one bounded, read-only systemd observation outside the release process."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

FIELDS = (
    "Id",
    "LoadState",
    "ActiveState",
    "SubState",
    "Result",
    "NRestarts",
    "WatchdogUSec",
    "WatchdogTimestampMonotonic",
    "NFileDescriptorStore",
    "MemoryCurrent",
    "MemoryHigh",
    "MemoryMax",
    "MemorySwapMax",
    "TasksCurrent",
    "TasksMax",
)
UNIT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_@.-]{0,111}\.service")
UNITS = {
    "d": 86_400_000_000,
    "h": 3_600_000_000,
    "min": 60_000_000,
    "s": 1_000_000,
    "ms": 1000,
    "us": 1,
    "µs": 1,
}


def number(text: str) -> int:
    if not re.fullmatch("[0-9]{1,19}", text) or int(text) > 2**63 - 1:
        raise ValueError("invalid manager counter")
    return int(text)


def gauge(text: str, *, limit=False) -> int | str | None:
    if text == "[not set]":
        return None
    if limit and text == "infinity":
        return "infinity"
    return number(text)


def watchdog_period(text: str) -> int:
    if text in ("0", "infinity"):
        return 0
    total = 0
    if not text.split():
        raise ValueError("missing watchdog interval")
    for component in text.split():
        match = re.fullmatch(r"([0-9]+)(d|h|min|s|ms|us|µs)", component)
        if match is None:
            raise ValueError("unrecognized watchdog interval")
        total += number(match[1]) * UNITS[match[2]]
    return number(str(total))


def snapshot(unit: str, user: bool) -> dict:
    if not UNIT.fullmatch(unit):
        raise ValueError("expected one local .service unit")
    # Do not query ExecStart, environments, journal text or process identifiers.
    command = [
        "systemctl",
        "--user" if user else "--system",
        "--no-pager",
        "--no-ask-password",
        "show",
        "--property=" + ",".join(FIELDS),
        "--",
        unit,
    ]
    result = subprocess.run(
        command,
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=5,
        check=True,
        env=dict(os.environ, LC_ALL="C", SYSTEMD_COLORS="0"),
    )
    if len(result.stdout) > 4096:
        raise ValueError("unexpected response length")
    lines = result.stdout.splitlines()
    fields = dict(row.split("=", 1) for row in lines)
    if len(lines) != len(FIELDS) or set(fields) != set(FIELDS):
        raise ValueError("missing, duplicate or unexpected manager properties")
    if fields["Id"] != unit or fields["LoadState"] != "loaded":
        raise ValueError("requested unit was not loaded with that identity")
    if any(
        not re.fullmatch(r"[a-z0-9-]{1,48}", fields[key])
        for key in ("Result", "ActiveState", "SubState")
    ):
        raise ValueError("invalid systemd state")
    heartbeat = number(fields["WatchdogTimestampMonotonic"])
    now = time.monotonic_ns() // 1000
    if heartbeat > now:
        raise ValueError("heartbeat clock mismatch")
    return {
        "schema": "nebula.supervisor.snapshot.v1",
        "unit": unit,
        "manager": "user" if user else "system",
        "unix_ms": time.time_ns() // 1_000_000,
        "state": fields["ActiveState"],
        "substate": fields["SubState"],
        "result": fields["Result"],
        "restarts": number(fields["NRestarts"]),
        "watchdog_us": watchdog_period(fields["WatchdogUSec"]),
        "heartbeat_age_us": now - heartbeat if heartbeat else None,
        "stored_fds": number(fields["NFileDescriptorStore"]),
        "memory": gauge(fields["MemoryCurrent"]),
        "memory_high": gauge(fields["MemoryHigh"], limit=True),
        "memory_max": gauge(fields["MemoryMax"], limit=True),
        "swap_max": gauge(fields["MemorySwapMax"], limit=True),
        "tasks": gauge(fields["TasksCurrent"]),
        "tasks_max": gauge(fields["TasksMax"], limit=True),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--user", action="store_true", help="query the current user's manager"
    )
    parser.add_argument("--unit", default="release-control-plane.service")
    parser.add_argument("output", type=Path, help="new private JSON file")
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("run on the Linux systemd host")
    try:
        data = snapshot(args.unit, args.user)
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(json.dumps(data, indent=2) + "\n")
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        parser.exit(1, f"supervisor snapshot failed: {exc}\n")


if __name__ == "__main__":
    main()
