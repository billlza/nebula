"""Exercise the public CLI and independently derive a v2 dependency fingerprint."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

APP = Path("work/package_app")
DEP = Path("work/package_dep")
LOCK = APP / "nebula.lock"


def invoke(command: str, diagnostic: str | None = None) -> None:
    args = [os.environ["NEBULA_BINARY"], command, str(APP)]
    if command == "check":
        args.extend(["--diag-format", "json"])
    result = subprocess.run(
        args,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    expected = 0 if diagnostic is None else 1
    if result.returncode != expected:
        raise RuntimeError(f"{command} returned {result.returncode}: {result.stderr}")
    if diagnostic is not None:
        rows = json.loads(result.stderr or result.stdout)
        if not any(row["code"] == diagnostic and row["severity"] == "error" for row in rows):
            raise RuntimeError(f"missing {diagnostic} in {rows}")


def legacy_hash(data: bytes) -> str:
    # The schema v2 source identity is a compatibility checksum.
    state = 1469598103934665603
    for value in data:
        state = ((state ^ value) * 1099511628211) & ((1 << 64) - 1)
    return f"{state:x}"


def check_lock() -> None:
    for root in (APP, DEP):
        shutil.copytree(Path("fixtures") / root.name, root)
    boundary = DEP / "src/extra.nb"
    for size in (0, 65535, 65536, 65537, 131073):
        boundary.write_bytes(b" " * size)
        invoke("update")
        package = next(
            item for item in tomllib.loads(LOCK.read_text(encoding="utf-8"))["package"]
            if item["name"] == "package-dep"
        )
        if package["source_kind"] != "path":
            raise RuntimeError("expected a local path dependency")
        source_text = ""
        for path in sorted((DEP / "src").glob("*.nb")):
            content = path.read_bytes()
            if os.name == "nt":
                content = content.replace(b"\r\n", b"\n")
            source_text += f"path=src/{path.name}\nhash={legacy_hash(content)}\n"
        source = legacy_hash(source_text.encode())
        integrity = legacy_hash(
            (
                "name=package-dep\nversion=0.1.0\nsource_kind=path\nresolved_rev=\n"
                f"manifest_hash={package['manifest_hash']}\nsource_fingerprint={source}\n"
            ).encode()
        )
        if (source, integrity) != (package["source_fingerprint"], package["integrity_fingerprint"]):
            raise RuntimeError(f"incompatible lock identity at size {size}: {package}")
        invoke("check")
    print("lock v2 content and integrity match")

    original = boundary.read_bytes()
    boundary.write_bytes(original[:65536] + b"\t" + original[65537:])
    invoke("check", "NBL-CLI-LOCK-STALE")
    boundary.write_bytes(original)
    text = LOCK.read_text(encoding="utf-8")
    LOCK.write_text(text.replace(f'integrity_fingerprint = "{integrity}"',
                                 'integrity_fingerprint = "0"'), encoding="utf-8")
    invoke("check", "NBL-CLI-LOCK-STALE")
    print("source and integrity drift rejected")

    for leaf, code in (("nebula.lock", "NBL-CLI-LOCK-READ"), ("nebula.toml", "NBL-CLI-PROJ-IO")):
        path = APP / leaf
        path.rename(path.with_suffix(".saved-" + path.suffix[1:]))
        path.mkdir()
        invoke("check", code)
        path.rmdir()
    print("unreadable project inputs diagnosed")


if __name__ == "__main__":
    check_lock()
