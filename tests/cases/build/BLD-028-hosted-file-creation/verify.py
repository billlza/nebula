from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

binary = Path(os.environ["NEBULA_BINARY"]).resolve(strict=True)
source = Path("work") / "private_sources.nb"
source.write_text(
    'fn main() -> Void {\n  print("hosted-source-ok")\n}\n', encoding="utf-8"
)
artifact = Path("artifacts") / "private_sources.out"
generated = Path("generated_cpp") / "private_sources.cpp"
metadata = artifact.with_name(artifact.name + ".nebmeta")
outputs = (generated, metadata, artifact)

for command in ("build", "run"):
    for path in outputs:
        path.unlink(missing_ok=True)
    args = [binary, command, source, "-o", artifact]
    if command == "run":
        args.extend(["--run-gate", "none"])
    result = subprocess.run(
        args,
        capture_output=True,
        check=False,
        text=True,
        timeout=120,
        umask=0o002 if os.name != "nt" else -1,
    )
    if result.returncode != 0:
        raise SystemExit(
            f"{command} failed ({result.returncode})\n{result.stdout}\n{result.stderr}"
        )
    if command == "run" and "hosted-source-ok" not in result.stdout.splitlines():
        raise SystemExit(f"generated code did not run: {result.stdout}")
    for path in outputs:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
            raise SystemExit(f"missing or invalid generated output: {path}")
        if os.name != "nt" and info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise SystemExit(
                f"non-owner writable output: {path} ({stat.filemode(info.st_mode)})"
            )

print("hosted source modes verified")
