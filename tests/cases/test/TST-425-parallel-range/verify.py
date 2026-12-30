"""Exercise the compiled command with independent extrema and exit-status oracles."""

import json
import os
from pathlib import Path
import subprocess

source = Path(os.environ["NEBULA_REPO_ROOT"]) / "examples/parallel_range/range.nb"
root = Path("work").resolve()
root.mkdir(exist_ok=True)
program = root / ("range.exe" if os.name == "nt" else "range")
subprocess.run(
    [os.environ["NEBULA_BINARY"], "build", source, "--warnings-as-errors",
     "--profile", "deep", "--mode", "release", "-o", program],
    check=True, timeout=90, stdin=subprocess.DEVNULL,
)


def run(*args):
    return subprocess.run(
        [program, *map(str, args)], capture_output=True, timeout=10, stdin=subprocess.DEVNULL
    )


for numbers in (
    [0], [-8, -8], [17, 0, -12, 17], [-(2**63), 0, 2**63 - 1],
    list(range(-128, 129)), list(range(200, -251, -1)),
):
    result = run(*numbers)
    assert result.returncode == 0 and not result.stderr, result
    assert json.loads(result.stdout) == {
        "count": len(numbers), "min": min(numbers), "max": max(numbers)
    }, result

usage = run()
assert usage.returncode == 2 and b"usage:" in usage.stdout, usage
for invalid in ("bad", "null", "true", "1.5", "[]", '"12"', 2**63, -(2**63) - 1):
    bad = run(6, invalid, 9)
    assert bad.returncode == 1, bad
    error = json.loads(bad.stdout)
    assert set(error) == {"argument", "error"}, bad
    assert error["argument"] == 2 and isinstance(error["error"], str) and error["error"], bad

print("parallel-range-ok")
