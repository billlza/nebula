"""Verify the primary locations of field errors before diagnostic grouping."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

PRELUDE = """struct Box<T> { value: T }
struct Root<T> { box: Box<T> }
fn main() -> Int {
  let root = Root(Box(5))
  """


def check(statement: str, *expected: tuple[str, int, str]) -> None:
    source = Path("work/fields.nb")
    source.write_text(PRELUDE + statement + "\n  return 0\n}\n", encoding="utf-8")
    command = [
        os.environ["NEBULA_BINARY"],
        "check",
        str(source),
        "--diag-format",
        "json",
        "--diag-view",
        "raw",
    ]
    run = subprocess.run(command, capture_output=True, timeout=30, check=False)
    if run.returncode != 1:
        raise AssertionError(f"{statement!r} returned {run.returncode}")
    found = []
    for row in json.loads(run.stderr):
        if (
            row["severity"] != "error"
            or row["category"] != "typecheck"
            or row["line"] != 5
            or row["end_line"] != 5
            or not source.samefile(row["path"])
        ):
            raise AssertionError(f"unexpected diagnostic for {statement!r}: {row!r}")
        start, end = row["col"] - 3, row["end_col"] - 3
        if not 0 <= start < end <= len(statement):
            raise AssertionError(f"invalid range {start}..{end} for {statement!r}")
        found.append((row["code"], start, statement[start:end]))
    if found != list(expected):
        raise AssertionError(f"{statement!r}: expected {expected!r}, got {found!r}")


if __name__ == "__main__":
    check("root.missing.value += 1", ("NBL-T080", 0, "root.missing"))
    check("root.box.missing *= 3", ("NBL-T080", 0, "root.box.missing"))
    check("root.box.value.value %= 3", ("NBL-T081", 0, "root.box.value.value"))
    check(
        "root.box.missing /= other",
        ("NBL-T080", 0, "root.box.missing"),
        ("NBL-T050", 20, "other"),
    )
    check(
        "root.box.missing -= root.box.other",
        ("NBL-T080", 0, "root.box.missing"),
        ("NBL-T080", 20, "root.box.other"),
    )
    # Two explicit accesses must still report two errors.
    explicit = "root.box.missing = root.box.missing + 1"
    check(explicit, ("NBL-T080", 0, explicit), ("NBL-T080", 19, "root.box.missing"))
    for statement, code in (
        ("root.box.value += 0.5", "NBL-T082"),
        ("root.box.value += true", "NBL-T070"),
        ("root.box.value = 0.5", "NBL-T082"),
    ):
        check(statement, (code, 0, statement))
    print("field-diagnostics-ok")
