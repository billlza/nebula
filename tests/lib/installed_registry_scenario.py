#!/usr/bin/env python3
"""Package, install, and exercise the exact installed hosted-registry helpers."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import sys
from pathlib import Path

from hosted_registry_scenario import run_command, run_scenario


def host_target() -> str:
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "darwin" and machine in {"arm64", "aarch64"}:
        return "darwin-arm64"
    if system == "darwin" and machine == "x86_64":
        return "darwin-x86_64"
    if system == "linux" and machine == "x86_64":
        return "linux-x86_64"
    raise RuntimeError(f"unsupported installed-registry host: {system}/{machine}")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_fixture(root: Path) -> None:
    (root / "dep" / "src").mkdir(parents=True, exist_ok=True)
    (root / "app" / "src").mkdir(parents=True, exist_ok=True)
    (root / "dep" / "nebula.toml").write_text(
        """schema_version = 1

[package]
name = "hosted_dep"
version = "1.2.3"
entry = "src/lib.nb"
src_dir = "src"
""",
        encoding="utf-8",
    )
    (root / "dep" / "src" / "lib.nb").write_text(
        """module lib

fn hosted_answer() -> Int {
  return 42
}
""",
        encoding="utf-8",
    )
    (root / "app" / "nebula.toml").write_text(
        """schema_version = 1

[package]
name = "installed-hosted-app"
version = "0.1.0"
entry = "src/main.nb"
src_dir = "src"

[dependencies]
hosted_dep = "1.2.3"
""",
        encoding="utf-8",
    )
    (root / "app" / "src" / "main.nb").write_text(
        """module main
import hosted_dep::lib

fn main() -> Void {
  if hosted_answer() == 42 {
    print("hosted-registry-installed-ok")
  } else {
    print("hosted-registry-installed-bad")
  }
}
""",
        encoding="utf-8",
    )


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        raise SystemExit("usage: installed_registry_scenario.py NEBULA_BINARY")
    repo_root = Path(os.environ["NEBULA_REPO_ROOT"]).resolve()
    source_binary = Path(argv[1]).resolve()
    root = Path("work/installed_hosted_registry").resolve()
    release_root = Path("work/release_asset_hosted_registry").resolve()
    install_root = Path("work/install-root-hosted-registry").resolve()
    for path in (root, release_root, install_root):
        shutil.rmtree(path, ignore_errors=True)
    root.mkdir(parents=True)
    release_root.mkdir(parents=True)

    target = host_target()
    version = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    run_command(
        [
            sys.executable,
            str(repo_root / "scripts" / "package_release.py"),
            "--binary",
            str(source_binary),
            "--target",
            target,
            "--output-dir",
            str(release_root),
        ],
        0,
        "installed registry release packaging",
    )
    assets = [path for path in release_root.glob("nebula-v*.tar.gz") if path.is_file()]
    if len(assets) != 1:
        raise RuntimeError(f"expected one packaged release archive, found {len(assets)}")
    asset = assets[0]
    (release_root / "SHA256SUMS.txt").write_text(
        f"{sha256_file(asset)}  {asset.name}\n", encoding="ascii"
    )
    run_command(
        [
            "bash",
            str(repo_root / "scripts" / "install.sh"),
            "--version",
            version,
            "--prefix",
            str(install_root),
            "--base-url",
            str(release_root),
        ],
        0,
        "installed registry release installation",
    )

    helper_root = install_root / "share" / "nebula" / "registry"
    server_script = helper_root / "server.py"
    client_script = helper_root / "client.py"
    installed_binary = install_root / "bin" / "nebula"
    if not all(path.is_file() for path in (server_script, client_script, installed_binary)):
        raise RuntimeError("installed registry layout is incomplete")
    write_fixture(root)
    run_scenario(
        "installed",
        installed_binary,
        root,
        server_script=server_script,
        client_script=client_script,
        command_env={**os.environ, "PYTHON": sys.executable},
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
