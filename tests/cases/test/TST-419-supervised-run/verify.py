"""Exercise the installed CLI contract, including real descendant cleanup."""

import os
import signal
import subprocess
import time
from pathlib import Path

root = Path("work/run-timeout").resolve()
root.mkdir(parents=True)
binary = os.environ["NEBULA_BINARY"]
source = root / "main.nb"
source.write_text(
    """import std::task
import std::time

async fn main() -> Int {
  if argc() == 1 { return 124 }
  if argv(1) == "hang" { await sleep(millis(30000)) }
  print(argv(1))
  return 0
}
""",
    encoding="utf-8",
)
args = [binary, "run", str(source), "--out-dir", "out"]
timer = "--run-timeout-ms"


def run(*flags, code=0, command=args):
    result = subprocess.run(
        [*command, *flags],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
        timeout=100,
    )
    if result.returncode != code:
        raise AssertionError((flags, result.returncode, result.stdout, result.stderr))
    if list(root.rglob(".nebula-exec*")):
        raise AssertionError("executable lease survived command")
    return result


for bad in ("0", "-1", "1ms", "2147483648", ""):
    assert "invalid --run-timeout-ms" in run(timer, bad, code=2).stderr
assert "duplicate option" in run(timer, "5", timer, "6", code=2).stderr
assert "missing value" in run(timer, code=2).stderr
assert (
    "unknown option"
    in run(timer, "1", code=2, command=[binary, "build", str(source)]).stderr
)

# Exit 124 by choice is distinct from a supervisor deadline.
returned = run(timer, "10000", code=124)
assert "run timeout" not in returned.stderr and "exit=124" in returned.stderr
reused = run("--reuse", timer, "10000", "--", timer)
assert "NBL-CLI-REUSE" in reused.stderr and timer in reused.stdout
timed = run("--no-build", timer, "250", "--", "hang", code=124)
assert (
    "run timeout after 250 ms" in timed.stderr and "cleanup confirmed" in timed.stderr
)
assert "recovered" in run("--no-build", timer, "10000", "--", "recovered").stdout

if os.name == "posix":
    script = root / "tree"
    script.write_text(
        """#!/bin/sh
trap '' TERM
(sleep 15; echo unexpected) &
echo ready > child-ready
wait
""",
        encoding="utf-8",
    )
    script.chmod(0o700)
    # Both child and grandchild inherit the output pipes. EOF after
    # cancellation proves the group no longer has a surviving writer.
    with subprocess.Popen(
        [*args, "--no-build", "-o", str(script), timer, "20000"],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as cli:
        deadline = time.monotonic() + 8
        while (
            not (root / "child-ready").exists()
            and cli.poll() is None
            and time.monotonic() < deadline
        ):
            time.sleep(0.02)
        if not (root / "child-ready").exists():
            raise AssertionError("fixture never reached its active state")
        cli.send_signal(signal.SIGTERM)
        stdout, stderr = cli.communicate(timeout=6)
        assert cli.returncode == -signal.SIGTERM and "unexpected" not in stdout, (
            cli.returncode,
            stderr,
        )
        assert not list(root.rglob(".nebula-exec*"))
print("TST-419-supervised-run-ok")
