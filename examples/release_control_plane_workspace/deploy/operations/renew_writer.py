"""Observe one systemd worker from a separate, least-privileged timer service."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import time

FIELDS = {
    "ActiveState": "active",
    "SubState": "running",
    "Type": "notify",
    "NotifyAccess": "main",
    "NFileDescriptorStore": "1",
}


def watchdog_sample(unit: str, user: bool, max_age: int) -> int:
    keys = [*FIELDS, "MainPID", "WatchdogTimestampMonotonic", "WatchdogUSec"]
    result = subprocess.run(
        [
            "systemctl",
            *(["--user"] if user else []),
            "show",
            "-p",
            ",".join(keys),
            "--",
            unit,
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=2,
    )
    fields = dict(line.split("=", 1) for line in result.stdout.splitlines())
    if set(fields) != set(keys) or any(fields[k] != v for k, v in FIELDS.items()):
        raise ValueError("worker supervision inactive")
    if int(fields["MainPID"]) <= 0 or fields["WatchdogUSec"] in ("", "0", "infinity"):
        raise ValueError("missing watchdog")
    pulse = int(fields["WatchdogTimestampMonotonic"])
    age = time.monotonic_ns() // 1000 - pulse
    if pulse <= 0 or not 0 <= age < max_age * 1_000_000:
        raise ValueError("no recent manager observation")
    return pulse


def renew(epoch: int, sample: int) -> str:
    # Use a separate libpq service file. Never put credentials in argv, output
    # or the worker environment. An unresponsive manager or DB stops renewal.
    if not os.environ.get("PGSERVICE") or not os.environ.get("PGSERVICEFILE"):
        raise ValueError("missing observer configuration")
    response = subprocess.run(
        ["psql", "-X", "-Atq", "-w", "-v", "ON_ERROR_STOP=1"],
        input=f"SET lock_timeout='1s'; SELECT plane_guard.renew({epoch},{sample});\n",
        capture_output=True,
        text=True,
        check=True,
        timeout=4,
    )
    receipt = response.stdout.strip()
    if receipt not in ("renewed", "unchanged"):
        raise ValueError("invalid renewal receipt")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unit", default="release-control-plane.service")
    parser.add_argument(
        "--user", action="store_true", help="use the user manager in an isolated lab"
    )
    parser.add_argument("--epoch", required=True, type=int)
    parser.add_argument(
        "--max-age", type=int, default=35, help="maximum heartbeat age in seconds"
    )
    args = parser.parse_args()
    if (
        not re.fullmatch(r"[\w.@-]+\.service", args.unit)
        or not 1 <= args.max_age <= 60
        or args.epoch < 1
    ):
        parser.error(
            "expected one service unit, positive epoch and watchdog age in 1..60 seconds"
        )
    try:
        sample = watchdog_sample(args.unit, args.user, args.max_age)
    except (OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, "writer renewal refused: no fresh supervisor evidence\n")
    try:
        receipt = renew(args.epoch, sample)
    except (OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, "writer renewal failed: no confirmed authority receipt\n")
    print(f"epoch {args.epoch} {receipt}")


if __name__ == "__main__":
    main()
