"""Exercise a real local dependency without writing to the SDK or the source checkout."""

from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from pathlib import Path

repo = Path(os.environ["NEBULA_REPO_ROOT"])
work = Path("work/header-locks").resolve()
app = work / "examples/crypto_hash_cli"
package = work / "official/nebula-crypto"
for dest in (app, package):
    source = repo / dest.relative_to(work)
    dest.mkdir(parents=True)
    shutil.copyfile(source / "nebula.toml", dest / "nebula.toml")
    shutil.copytree(source / "src", dest / "src", copy_function=shutil.copyfile)
native = package / "native"
shutil.copytree(repo / native.relative_to(work), native, copy_function=shutil.copyfile)
lock = app / "nebula.lock"


def invoke(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [os.environ["NEBULA_BINARY"], *args],
        env={**os.environ, "NEBULA_BACKEND_SDK_ROOT": str(work / "official")},
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False,
    )


def refresh() -> tuple[str, str]:
    result = invoke("update", str(app))
    if result.returncode or "warning:" in result.stdout + result.stderr:
        raise AssertionError(f"project update failed: {result!r}")
    entries = tomllib.loads(lock.read_text(encoding="utf-8"))["package"]
    dependency, = [p for p in entries if p["name"] == "nebula-crypto"]
    return dependency["source_fingerprint"], dependency["integrity_fingerprint"]


baseline = refresh()
original_lock = lock.read_bytes()
headers = sorted(
    path for path in native.rglob("*")
    if path.is_file() and path.suffix in {".h", ".hpp", ".hh", ".hxx"}
    and "vendor" not in path.relative_to(native).parts
)
if not {"hash_bytes.hpp", "secure_memory.hpp"}.issubset(h.name for h in headers):
    raise AssertionError("native header fixture is incomplete")

missing = []
for header in headers:
    original = header.read_bytes()
    try:
        header.write_bytes(original + b"\n// Header change for project lock verification\n")
        if header.name == "hash_bytes.hpp":
            check = invoke("check", str(app), "--diag-format", "json")
            if check.returncode != 1 or "NBL-CLI-LOCK-STALE" not in check.stdout + check.stderr:
                raise AssertionError(f"expected a stale dependency lock: {check!r}")
            if "source fingerprint changed for package nebula-crypto" not in check.stdout + check.stderr:
                raise AssertionError(f"missing native source diagnostic: {check!r}")
            if lock.read_bytes() != original_lock:
                raise AssertionError("checking a stale lock must not repair it")
        changed = refresh()
        if changed[0] == baseline[0] or changed[1] == baseline[1]:
            missing.append(str(header.relative_to(native)))
    finally:
        header.write_bytes(original)
    if refresh() != baseline or lock.read_bytes() != original_lock:
        raise AssertionError(f"restoring {header.name} did not restore the original lock")

if missing:
    raise AssertionError(f"untracked native header changes: {missing}")
print("native-header-locks-ok", len(headers))
