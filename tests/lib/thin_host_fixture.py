"""Build and run a thin-host example with an isolated lockfile and an exact entry path."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Literal

from workspace_command import nebula, require_success


def copy_thin_host(
    repo: Path,
    example: Literal["thin_host_gui_host_shell", "thin_host_media_player"],
    *,
    root: Path = Path("work/host-src"),
) -> Path:
    app = Path("examples") / example
    # copytree copies the leaf mode only. Its implicit parents would otherwise
    # inherit the caller's mask and could be writable by the group.
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    (root / app.parent).mkdir(mode=0o700, exist_ok=True)
    # Both the manifest and host.cpp resolve ../../official relative to app.
    shutil.copytree(repo / app, root / app)
    shutil.copytree(repo / "official", root / "official")
    return root / app


def build_thin_host(app: Path, entry: Path, *, binary: Path | None = None) -> None:
    compiler = os.environ["NEBULA_BINARY"] if binary is None else str(binary)
    for args in (("update", app), ("check", app), ("build", app, "--out", entry)):
        result = nebula(compiler, *args)
        require_success(result, f"{app.name} {args[0]}")
        if "warning:" in result.stdout or "warning:" in result.stderr:
            raise SystemExit(
                f"{app.name} {args[0]} warned:\n{result.stdout}\n{result.stderr}"
            )
    if not entry.is_file():
        raise SystemExit(f"entry binary missing after build: {entry}")


def run_thin_host(
    entry: Path,
    env: dict[str, str] | None = None,
    *,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    # Windows may otherwise search for a sibling with an implicit .exe suffix.
    # The compiler promises the exact (possibly extensionless) --out path.
    image = str(entry.resolve(strict=True))
    result = subprocess.run(
        [image],
        executable=image,
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
        timeout=30,
        check=False,
    )
    require_success(result, entry.name)
    return result
