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
PREVIOUS_FILES = {
    "share/nebula/install-manifest.txt": b"prior.txt\n",
    "prior.txt": b"previous installation",
}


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


def invoke_installer(
    repo: Path,
    root: Path,
    version: str,
    prefix: Path,
    *,
    attestations_flag: bool = False,
    env: dict[str, str] | None = None,
) -> tuple[int, str]:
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
        if attestations_flag:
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
        if attestations_flag:
            command.append("--verify-attestations")
    run = subprocess.run(
        command, env=env, text=True, capture_output=True, check=False, timeout=60
    )
    output = run.stdout + run.stderr
    print(output, end="")
    return run.returncode, output


def prepare_previous_install(prefix: Path) -> None:
    (prefix / "share/nebula").mkdir(parents=True)
    for name, content in PREVIOUS_FILES.items():
        (prefix / name).write_bytes(content)


def check_previous_install(prefix: Path) -> None:
    paths = {p.relative_to(prefix).as_posix(): p for p in prefix.rglob("*")}
    if paths.keys() != {"share", "share/nebula", *PREVIOUS_FILES}:
        raise AssertionError("verification failure changed the installation layout")
    if any(p.is_symlink() for p in (prefix, *paths.values())):
        raise AssertionError("verification failure replaced installation paths")
    for name, content in PREVIOUS_FILES.items():
        if paths[name].read_bytes() != content:
            raise AssertionError(f"verification failure changed {name}")


def run_installer(mode: str) -> int:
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
        timeout=120,
    )
    asset = root / archive_name(version, target)
    checksum = sha256_file(asset)
    if mode == "checksum":
        # Change exactly one digit, keeping the package and checksum syntax valid.
        checksum = ("1" if checksum[0] == "0" else "0") + checksum[1:]
    (root / "SHA256SUMS.txt").write_text(
        f"{checksum}  {asset.name}\n", encoding="utf-8"
    )
    if mode == "checksum":
        prefix = root / "prefix-checksum"
        prepare_previous_install(prefix)
        rc, output = invoke_installer(repo, root, version, prefix)
        if rc != 1 or f"checksum mismatch for {asset.name}" not in output:
            raise AssertionError(f"expected checksum rejection, got exit {rc}")
        check_previous_install(prefix)
        print("installer-checksum-rejected")
        return rc

    reject = mode == "failure"
    tools = root / "commands"
    create_recorder(tools)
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
            prepare_previous_install(prefix)
        rc, output = invoke_installer(
            repo, root, version, prefix, attestations_flag=not stop, env=env
        )
        if rc != int(reject):
            raise AssertionError(f"unexpected installer exit {rc} at check {stop}")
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
            check_previous_install(prefix)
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
    return rc


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["record", *args]:
            raise SystemExit(record(args))
        case ["create", path]:
            create_recorder(Path(path))
        case ["install", ("success" | "failure" | "checksum") as mode]:
            raise SystemExit(run_installer(mode))
        case _:
            raise SystemExit(
                "expected create DIRECTORY or install success|failure|checksum"
            )
