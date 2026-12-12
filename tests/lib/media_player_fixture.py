"""Build each media-player scenario with its own complete example and lockfile."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from workspace_command import nebula, require_success


def copy_media_player(repo: Path) -> Path:
    root = Path("work/player-src")
    app = Path("examples/thin_host_media_player")
    # Both the manifest and host.cpp resolve ../../official relative to app.
    shutil.copytree(repo / app, root / app)
    shutil.copytree(repo / "official", root / "official")
    return root / app


def build_media_player(app: Path, entry: Path) -> None:
    binary = os.environ["NEBULA_BINARY"]
    for args in (("update", app), ("check", app), ("build", app, "--out", entry)):
        result = nebula(binary, *args)
        require_success(result, f"media player {args[0]}")
        if "warning:" in result.stdout or "warning:" in result.stderr:
            raise SystemExit(f"media player {args[0]} warned:\n{result.stdout}\n{result.stderr}")


def run_media_player(entry: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [entry], capture_output=True, text=True, env=env, timeout=30, check=False
    )
    require_success(result, "media player")
    return result
