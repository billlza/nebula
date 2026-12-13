"""Run the real installers against packaged inputs and record the verifier protocol."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

REPOSITORY = "billlza/nebula"
PREDICATE = "https://spdx.dev/Document/v2.3"
VERIFIED = (
    "Verified checksum, provenance, and SBOM attestations with gh before installation."
)


def create_recorder(directory: Path) -> None:
    """Expose the existing local command fixture to native processes on both hosts."""
    directory.mkdir(parents=True, exist_ok=False)
    if os.name == "nt":
        (directory / "gh.cmd").write_text(
            f'@echo off\n"{sys.executable}" -W error "{Path(__file__).resolve()}" record %*\nexit /b %errorlevel%\n',
            encoding="utf-8",
        )
    else:
        tool = directory / "gh"
        command = shlex.join(
            [sys.executable, "-W", "error", str(Path(__file__).resolve()), "record"]
        )
        tool.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
        tool.chmod(0o700)


def record(args: list[str]) -> int:
    """Accept only the test suite's empty bundle fixtures and expected argument layout."""
    if len(args) not in (9, 11) or args[:2] != ["attestation", "verify"]:
        raise ValueError(f"unexpected verifier arguments: {args!r}")
    subject = Path(args[2])
    bundle = Path(args[8])
    if not subject.is_file() or bundle.read_text(encoding="utf-8").strip() != "{}":
        raise ValueError("expected local subject and empty test bundle")
    expected = [
        "--repo",
        REPOSITORY,
        "--signer-workflow",
        f"{REPOSITORY}/.github/workflows/release.yml",
        "--bundle",
    ]
    if args[3:8] != expected:
        raise ValueError("repository or signer workflow changed")
    predicate = (
        ["--predicate-type", PREDICATE]
        if bundle.name.endswith(".sbom.intoto.jsonl")
        else []
    )
    if args[9:] != predicate:
        raise ValueError(f"unexpected predicate for {bundle.name}")
    with Path(os.environ["NEBULA_TEST_GH_LOG"]).open("a", encoding="utf-8") as log:
        print("gh", *args, file=log)
    return int(os.environ.get("NEBULA_TEST_REJECT_BUNDLE") == bundle.name)


def run_installer(reject: bool) -> int:
    repo = Path(os.environ["NEBULA_REPO_ROOT"])
    sys.path.insert(0, str(repo / "scripts"))
    from release_lib import (
        archive_name,
        ensure_supported_target,
        sha256_file,
        staging_dir_name,
    )
    from verify_toolchain_profile import host_target

    target = ensure_supported_target(host_target())
    root = Path("work/installer").resolve()
    tools = root / "commands"
    create_recorder(tools)
    version = (repo / "VERSION").read_text(encoding="utf-8").strip()
    subprocess.run(
        [
            sys.executable,
            str(repo / "scripts/package_release.py"),
            "--binary",
            os.environ["NEBULA_BINARY"],
            "--target",
            target.target,
            "--output-dir",
            str(root),
        ],
        check=True,
    )
    asset = root / archive_name(version, target)
    (root / "SHA256SUMS.txt").write_text(
        f"{sha256_file(asset)}  {asset.name}\n", encoding="utf-8"
    )
    stem = staging_dir_name(version, target)
    checks = [
        ("SHA256SUMS.txt", "SHA256SUMS.txt.intoto.jsonl"),
        (asset.name, f"{stem}.provenance.intoto.jsonl"),
        (asset.name, f"{stem}.sbom.intoto.jsonl"),
    ]
    for _, name in checks:
        (root / name).write_text("{}\n", encoding="utf-8")

    for stop in (1, 2, 3) if reject else (0,):
        prefix = root / f"prefix-{stop}"
        log = root / f"commands-{stop}.log"
        env = dict(
            os.environ,
            NEBULA_TEST_GH_LOG=str(log),
            PATH=str(tools) + os.pathsep + os.environ["PATH"],
        )
        if stop:
            env["NEBULA_INSTALL_VERIFY_ATTESTATIONS"] = "1"
            env["NEBULA_TEST_REJECT_BUNDLE"] = checks[stop - 1][1]
            manifest = prefix / "share/nebula/install-manifest.txt"
            manifest.parent.mkdir(parents=True)
            manifest.write_bytes(b"prior.txt\n")
            (prefix / "prior.txt").write_bytes(b"previous installation")
        if os.name == "nt":
            command = [
                "pwsh",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                str(repo / "scripts/install.ps1"),
                "-Version",
                version,
                "-InstallPrefix",
                str(prefix),
                "-BaseUrl",
                str(root),
            ]
            if not stop:
                command.append("-VerifyAttestations")
        else:
            command = [
                "bash",
                str(repo / "scripts/install.sh"),
                "--version",
                version,
                "--prefix",
                str(prefix),
                "--base-url",
                str(root),
            ]
            if not stop:
                command.append("--verify-attestations")
        run = subprocess.run(
            command, env=env, text=True, capture_output=True, check=False
        )
        output = run.stdout + run.stderr
        print(output, end="")
        if run.returncode != int(reject):
            raise AssertionError(
                f"unexpected installer exit {run.returncode} at check {stop}"
            )
        lines = log.read_text(encoding="utf-8").splitlines()
        expected = checks[:stop] if stop else checks
        for line, (subject, bundle) in zip(lines, expected, strict=True):
            if (
                not line.startswith("gh attestation verify ")
                or f"{subject} --repo " not in line
                or bundle not in line
            ):
                raise AssertionError(f"unexpected verifier call: {line}")
        binary = prefix / "bin" / target.binary_name
        if stop:
            if VERIFIED in output or binary.exists():
                raise AssertionError("a rejected bundle reached installation")
            if (
                manifest.read_bytes() != b"prior.txt\n"
                or (prefix / "prior.txt").read_bytes() != b"previous installation"
            ):
                raise AssertionError(
                    "verification failure changed the existing installation"
                )
            print(f"installer-rejected-{stop}")
        elif (
            VERIFIED not in output
            or not binary.is_file()
            or not os.access(binary, os.X_OK)
        ):
            raise AssertionError(
                "successful verification did not install the executable"
            )
        else:
            print("installer-verifier-contract-ok")
    return run.returncode


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["record", *args]:
            raise SystemExit(record(args))
        case ["create", path]:
            create_recorder(Path(path))
        case ["install", ("success" | "failure") as mode]:
            raise SystemExit(run_installer(mode == "failure"))
        case _:
            raise SystemExit("expected create DIRECTORY or install success|failure")
