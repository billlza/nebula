"""Observe actual compiler inputs while forwarding every invocation to Clang."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

root = Path("work/mixed").resolve()
(root / "src").mkdir(parents=True)
(root / "nebula.toml").write_text(
    """schema_version = 1
[package]
name = "mixed-order"
version = "0.1.0"
entry = "src/main.nb"
src_dir = "src"

[native]
c_sources = ["first.c", "second.c", "third.c"]
cxx_sources = ["bridge.cpp"]
""",
    encoding="utf-8",
)
(root / "src/main.nb").write_text(
    """module main
extern fn combined() -> Int
fn main() -> Int {
  expect_eq(combined(), 42)
  print("mixed native compilation ok")
  return 0
}
""",
    encoding="utf-8",
)
for name, number in (("first", 11), ("second", 14), ("third", 17)):
    (root / f"{name}.c").write_text(
        f"int {name}(void) {{ return {number}; }}\n", encoding="utf-8"
    )
(root / "bridge.cpp").write_text(
    """#include <cstdint>
extern "C" int first(void);
extern "C" int second(void);
extern "C" int third(void);
std::int64_t combined() { return first() + second() + third(); }
""",
    encoding="utf-8",
)
wrapper = root / "observe-cxx"
wrapper.write_text(
    r"""#!/bin/sh
set -eu
base="$(dirname "$0")"
mode="$(cat "$base/mode")"
events="$base/$mode"
previous=
source=
objects=
for arg in "$@"; do
  case "$previous" in
    -c) source="$(basename "$arg")" ;;
  esac
  case "$arg" in
    */.nebula-obj-*/*.o) objects="$objects $(basename "$arg")" ;;
  esac
  previous="$arg"
done
if test -n "$source"; then
  printf '%s\n' "$objects" > "$events/$source.output"
  if test "$mode" = serial; then
    printf '%s\n' "$source" >>"$events/order"
  else
    case "$source" in
      *.cpp)
        mkdir "$events/$source"
        i=0
        while ! test -d "$events/main.cpp" || ! test -d "$events/bridge.cpp"; do
          i=$((i+1))
          if test "$i" -ge 500; then
            echo "both C++ jobs must be admitted before C jobs" >&2
            exit 46
          fi
          sleep 0.02
        done ;;
      *.c)
        if ! test -d "$events/main.cpp" || ! test -d "$events/bridge.cpp"; then
          echo "C job started before both C++ jobs" >&2
          exit 47
        fi
        mkdir "$events/$source" ;;
    esac
  fi
elif test -n "$objects"; then
  printf '%s\n' "$objects" > "$events/objects"
fi
exec clang++ "$@"
""",
    encoding="utf-8",
)
wrapper.chmod(0o700)

sources = ["main.cpp", "first.c", "second.c", "third.c", "bridge.cpp"]
for mode, jobs in (("serial", 1), ("parallel", 2)):
    events = root / mode
    events.mkdir()
    (root / "mode").write_text(mode, encoding="ascii")
    env = dict(os.environ, CXX=str(wrapper), NEBULA_BUILD_JOBS=str(jobs))
    binary = events / "program"
    build = subprocess.run(
        [os.environ["NEBULA_BINARY"], "build", root, "-o", binary],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if build.returncode:
        raise AssertionError(f"{mode} compile failed: {build.stderr[-1200:]}")
    if mode == "serial":
        order = (events / "order").read_text(encoding="utf-8").splitlines()
        if order != sources:
            raise AssertionError(f"serial order changed: {order}")
    elif {p.name for p in events.iterdir() if p.is_dir()} != set(sources):
        raise AssertionError("parallel build did not include every source exactly once")
    for idx, source in enumerate(sources):
        output = (events / f"{source}.output").read_text(encoding="utf-8").split()
        if output != [f"{idx}.o"]:
            raise AssertionError(f"{mode} object changed for {source}: {output}")
    objects = (events / "objects").read_text(encoding="utf-8").split()
    if objects != [f"{idx}.o" for idx in range(len(sources))]:
        raise AssertionError(f"link order changed: {objects}")
    run = subprocess.run([binary], capture_output=True, text=True, timeout=10, check=True)
    if run.stdout != "mixed native compilation ok\n" or run.stderr:
        raise AssertionError(f"unexpected {mode} result: {run.stdout!r}, {run.stderr!r}")
print("mixed native compilation ok")
