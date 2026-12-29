"""Run the CLI on real files. Python bytes.split uses the same six ASCII spaces."""

import json
import os
from pathlib import Path
import subprocess

source = Path(os.environ["NEBULA_REPO_ROOT"]) / "examples/parallel_text/count.nb"
root = Path("work").resolve()
root.mkdir(exist_ok=True)
program = root / ("count.exe" if os.name == "nt" else "count")
subprocess.run(
    [os.environ["NEBULA_BINARY"], "build", source, "--warnings-as-errors",
     "--profile", "deep", "--mode", "release", "-o", program],
    check=True, timeout=90, stdin=subprocess.DEVNULL,
)


def run(*paths):
    return subprocess.run(
        [program, *paths], capture_output=True, timeout=10, stdin=subprocess.DEVNULL
    )


path = root / "input data.txt"
for data in (
    b"", b"\n", b"\r\n\n", b"unterminated", b"\x00\x00 a\x00b",
    "宇宙\tnebula\u00a0two\r\nthree".encode(),
    b" \t\v\f\r\n" * 3, b"abc def\n" * 131072 + b"tail",
):
    path.write_bytes(data)
    result = run(path)
    assert result.returncode == 0 and not result.stderr, result
    assert json.loads(result.stdout) == {
        "lines": data.count(b"\n") + int(bool(data) and not data.endswith(b"\n")),
        "words": len(data.split()),
        "bytes": len(data),
    }, result

assert run().returncode == 2
path.write_bytes(b"\xff")
bad = run(path)
assert bad.returncode == 1 and b"UTF-8" in bad.stdout, bad
missing = run(root / "missing.txt")
assert missing.returncode == 1 and b"missing.txt" in missing.stdout, missing
print("parallel-text-ok")
