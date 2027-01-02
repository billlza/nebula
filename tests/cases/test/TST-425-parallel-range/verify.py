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

for start, end in ((0, 1), (1, 4), (0, 5), (4, 5)):
    values = [1000, 21, 30, 9, -1000]
    window = values[start:end]
    result = run("--slice", start, end, *values)
    assert result.returncode == 0 and not result.stderr, result
    assert json.loads(result.stdout) == {
        "count": len(window), "min": min(window), "max": max(window)
    }, result

assert run("--slice", 0, 2).returncode == 2
for start, end, position in (("bad", 2, 2), (0, "bad", 3)):
    bad = run("--slice", start, end, 1, 2)
    assert bad.returncode == 1 and json.loads(bad.stdout)["argument"] == position, bad
for start, end in ((-1, 1), (0, 3), (2, 1), (0, 2**63 - 1)):
    bad = run("--slice", start, end, 1, 2)
    assert bad.returncode == 1 and bad.stdout.strip() == b"invalid vector range", bad
empty = run("--slice", 2, 2, 1, 2)
assert empty.returncode == 1 and empty.stdout.strip() == b"cannot summarize an empty range", empty
bad = run("--slice", 0, 1, 1, "bad")
assert bad.returncode == 1 and json.loads(bad.stdout)["argument"] == 5, bad
print("parallel-range-ok")
