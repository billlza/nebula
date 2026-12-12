from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

root = Path("work/compile").resolve()
(root / "src").mkdir(parents=True)
wrapper = root / "observed-cxx"
binary = root / "program"
metadata = root / "program.nebmeta"
command = [os.environ["NEBULA_BINARY"], "build", str(root), "-o", str(binary)]
(root / "nebula.toml").write_text(
    """schema_version = 1
[package]
name = "compile-units"
version = "0.1.0"
entry = "src/main.nb"
src_dir = "src"
host_cxx = ["left.cpp", "right.cpp"]
""",
    encoding="utf-8",
)
for name, value in (("left", 20), ("right", 22)):
    (root / f"{name}.cpp").write_text(
        f"#include <cstdint>\nstd::int64_t {name}() {{ return {value}; }}\n",
        encoding="utf-8",
    )

wrapper.write_text(
    r"""#!/bin/sh
set -eu
compile=no
first=no
for argument in "$@"; do
  case "$argument" in
    -c) compile=yes ;;
    -fsyntax-only) exec clang++ "$@" ;;
    */left.cpp) first=yes ;;
  esac
done
if test "$compile" != yes; then exec clang++ "$@"; fi
base="$(dirname "$0")"
mode="$(cat "$base/mode")"
events="$base/$mode"
record() {
  printf '%s\n' "$$" >"$events/started-$$"
  if test "$mode" = serial; then
    mkdir "$events/only"
    return
  fi
  count=0
  while test "$count" -lt 500; do
    set -- "$events"/started-*
    if test "$#" -ge 2; then return; fi
    count=$((count+1))
    sleep 0.02
  done
  echo "second compilation unit never started" >&2
  exit 29
}
record
case "$mode" in
  serial) trap 'rmdir "$events/only"' EXIT ;;
  failure)
    if test "$first" = yes; then
      echo "deliberate compile failure" >&2
      exit 37
    fi
    exec sleep 45 ;;
  interrupt) exec sleep 45 ;;
esac
clang++ "$@"
""",
    encoding="utf-8",
)
wrapper.chmod(0o700)


def prepare(mode: str, jobs: int) -> dict[str, str]:
    (root / mode).mkdir()
    (root / "mode").write_text(mode, encoding="ascii")
    (root / "src/main.nb").write_text(
        f"""module main
extern fn left() -> Int
extern fn right() -> Int
fn main() -> Int {{
  if left() + right() != 42 {{ return 1 }}
  print("{mode}")
  return 0
}}
""",
        encoding="utf-8",
    )
    return dict(os.environ, CXX=str(wrapper), NEBULA_BUILD_JOBS=str(jobs))


for mode, jobs in (("serial", 1), ("parallel", 2)):
    result = subprocess.run(command, env=prepare(mode, jobs), capture_output=True, text=True, timeout=40, check=False)
    if result.returncode or len(list((root / mode).glob("started-*"))) != 3:
        raise AssertionError(f"{mode} compilation failed: {result.stderr[-1400:]}")
    actual = subprocess.run([binary], check=True, capture_output=True, text=True, timeout=10)
    if actual.stdout.strip() != mode:
        raise AssertionError(f"{mode} executable did not use every object")

published = {file: file.read_bytes() for file in (binary, metadata)}
invalid = subprocess.run(command, env=prepare("invalid", 0), capture_output=True, text=True, timeout=20, check=False)
if invalid.returncode == 0 or "NEBULA_BUILD_JOBS" not in invalid.stderr:
    raise AssertionError(f"invalid job limit was not diagnosed: {invalid.stderr[-1200:]}")
if list((root / "invalid").glob("started-*")):
    raise AssertionError("invalid job limit started a compilation unit")
if any(file.read_bytes() != previous for file, previous in published.items()):
    raise AssertionError("invalid job limit replaced a published file")

for mode in ("failure", "interrupt"):
    env = prepare(mode, 2)
    with subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        try:
            if mode == "interrupt":
                deadline = time.monotonic() + 15
                while len(list((root / mode).glob("started-*"))) < 2:
                    if proc.poll() is not None or time.monotonic() >= deadline:
                        raise AssertionError("did not reach two concurrent compilation units")
                    time.sleep(0.02)
                proc.send_signal(signal.SIGINT)
            output, _ = proc.communicate(timeout=12)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
    if mode == "failure":
        if proc.returncode == 0 or b"deliberate compile failure" not in output:
            raise AssertionError(f"lost compiler failure: {output[-1200:]!r}")
    elif proc.returncode not in (130, -signal.SIGINT):
        raise AssertionError(f"lost interruption: {proc.returncode} {output[-1200:]!r}")
    markers = list((root / mode).glob("started-*"))
    if len(markers) != 2:
        raise AssertionError(f"{mode} launched an unexpected number of units: {len(markers)}")
    for marker in markers:
        pid = int(marker.name.removeprefix("started-"))
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        raise AssertionError(f"{mode} left a compiler running")
    if any(file.read_bytes() != previous for file, previous in published.items()):
        raise AssertionError(f"{mode} replaced a published file")
    if any(path.name.startswith((".nebula-obj-", ".nebula-txn-")) for path in root.iterdir()):
        raise AssertionError(f"{mode} left staging files")
print("bounded parallel compilation and cleanup ok")
