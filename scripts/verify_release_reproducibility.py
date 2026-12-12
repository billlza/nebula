#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

from release_lib import (
    archive_name,
    backend_sdk_archive_name,
    ensure_supported_target,
    read_repo_version,
    repo_root_from,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Rebuild Nebula release archives and require byte-identical output"
    )
    parser.add_argument("--binary", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--include-backend-sdk", action="store_true")
    return parser.parse_args()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as input_file:
        for chunk in iter(lambda: input_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    args = parse_args()
    repo_root = repo_root_from(Path(__file__))
    version = read_repo_version(repo_root)
    target = ensure_supported_target(args.target)
    binary = Path(args.binary).resolve(strict=True)
    output_dir = Path(args.output_dir).resolve(strict=True)

    expected = [output_dir / archive_name(version, target)]
    if args.include_backend_sdk:
        if target.target != "linux-x86_64":
            raise SystemExit("--include-backend-sdk is only supported for linux-x86_64")
        expected.append(output_dir / backend_sdk_archive_name(version))
    for path in expected:
        if not path.is_file():
            raise SystemExit(f"release reproducibility check is missing the first archive: {path}")

    with tempfile.TemporaryDirectory(prefix="nebula-release-reproducibility-") as raw_temp:
        rebuilt_dir = Path(raw_temp)
        command = [
            sys.executable,
            str(repo_root / "scripts" / "package_release.py"),
            "--binary",
            str(binary),
            "--target",
            target.target,
            "--output-dir",
            str(rebuilt_dir),
        ]
        if args.include_backend_sdk:
            command.append("--include-backend-sdk")
        subprocess.run(command, cwd=repo_root, check=True, timeout=600)

        for original in expected:
            rebuilt = rebuilt_dir / original.name
            if not rebuilt.is_file():
                raise SystemExit(f"release reproducibility rebuild did not produce: {rebuilt}")
            original_sha256 = sha256(original)
            rebuilt_sha256 = sha256(rebuilt)
            if (
                original.stat().st_size != rebuilt.stat().st_size
                or original_sha256 != rebuilt_sha256
            ):
                raise SystemExit(
                    f"release archive is not byte reproducible: {original.name} "
                    f"({original_sha256} != {rebuilt_sha256})"
                )
            print(f"reproducible {original_sha256}  {original.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
