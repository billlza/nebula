#!/usr/bin/env python3
"""Replay a pinned hosted v1 library or rebuild it with an attested compiler."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tarfile
import tempfile
import zipfile
from hashlib import sha256
from pathlib import Path

from abi_artifacts import (
    INFRASTRUCTURE_ERROR_RETURN_CODE,
    ROOT,
    InvocationError,
    check_image,
    native_target,
    release_compiler,
    run,
    snapshot,
    version_number,
)
from release_lib import SUPPORTED_TARGETS, ReleaseTarget, read_repo_version, sha256_file

CASE = ROOT / "tests/cases/abi/ABI-050-host-v1-history"
SOURCE_DIGEST = "19416a16c6a298d03097a039ccbed5208e66f15046e6860896b0f290e663d540"
LANGUAGES = ("c11", "c++20")
LIBRARIES = {"darwin": "libkit-Z.dylib", "linux": "libkit-Z.so", "windows": "kit-Z.dll"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--binary", required=True, type=Path, help="current Nebula compiler"
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser(
        "same-build", help="exercise the matrix with today's compiler on both sides"
    )
    replay = modes.add_parser(
        "retained", allow_abbrev=False, help="load archived local images"
    )
    release = modes.add_parser(
        "release", allow_abbrev=False, help="use a verified compiler archive"
    )
    for mode in (replay, release):
        mode.add_argument("--target", required=True, choices=SUPPORTED_TARGETS)
    replay.add_argument("--revision", required=True, choices=(1, 2), type=int)
    replay.add_argument("--library", required=True, nargs=2, metavar=("PATH", "SHA256"))
    replay.add_argument("--c11-host", nargs=2, metavar=("PATH", "SHA256"))
    replay.add_argument("--cpp20-host", nargs=2, metavar=("PATH", "SHA256"))
    release.add_argument("--directory", type=Path, required=True)
    release.add_argument("--version", required=True)
    release.add_argument("--source-commit", required=True)
    release.add_argument("--archive-sha256", required=True)
    release.add_argument("--trusted-root", type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "retained" and bool(args.c11_host) != bool(args.cpp20_host):
        parser.error("provide both retained hosts or neither")
    return args


def build(compiler: Path, directory: Path, revision: int) -> None:
    source = (CASE / "v1/kit-Z.nb").read_text(encoding="utf-8")
    if sha256(source.encode()).hexdigest() != SOURCE_DIGEST:
        raise ValueError("unexpected ABI-050 source")
    path = directory / "kit-Z.nb"
    path.write_text(source.replace(" + 1", f" + {revision}"), encoding="utf-8")
    run(
        compiler,
        "build",
        path,
        "--profile",
        "deep",
        "--mode",
        "release",
        "--warnings-as-errors",
        "--emit",
        "sharedlib",
        "--panic",
        "unwind",
        "--out-dir",
        directory,
        cwd=directory,
    )


def hosts(directory: Path, target: ReleaseTarget) -> dict[str, Path]:
    """Link each probe once using its own compiler's header and import library."""
    cc = os.environ.get("CC", "clang")
    cxx = os.environ.get("CXX", "clang++")
    dialects = {
        "c11": [cc, "-std=c11", "-Wstrict-prototypes"],
        "c++20": [cxx, "-std=c++20", "-x", "c++"],
    }
    arch = ["-arch", target.arch] if target.platform == "darwin" else []
    if target.platform == "windows":
        link = ["libkit-Z.dll.a"]
    else:
        origin = "@executable_path" if target.platform == "darwin" else "$ORIGIN"
        link = ["-L.", "-lkit-Z", f"-Wl,-rpath,{origin}"]
    result = {}
    for caller, provider in (LANGUAGES, LANGUAGES[::-1]):
        for role, dialect in (("host", caller), ("provider", provider)):
            run(
                *dialects[dialect],
                *arch,
                "-Wall",
                "-Wextra",
                "-Werror",
                "-pedantic",
                "-I.",
                "-c",
                CASE / f"{role}.c",
                "-o",
                f"{role}.o",
                cwd=directory,
            )
        path = directory / f"{caller}.exe"
        run(cxx, *arch, "host.o", "provider.o", *link, "-o", path, cwd=directory)
        result[caller] = path
    return result


def stage_hosts(
    images: dict[str, tuple[Path, str]],
    out: Path,
    target: ReleaseTarget,
) -> dict[str, Path]:
    copies = {}
    for dialect, (path, digest) in images.items():
        dest = out / f"probe-{dialect}.exe"
        snapshot(path, dest, digest=digest)
        check_image(dest, target, library=False)
        dest.chmod(0o700)
        copies[dialect] = dest
    if len({sha256_file(path) for path in copies.values()}) != len(images):
        raise ValueError("retained hosts must be independent images")
    return copies


def matrix(
    workspace: Path,
    target: ReleaseTarget,
    probes: dict[str, Path],
    libraries: dict[str, tuple[Path, int]],
) -> list[dict[str, str | int]]:
    """The same probe bytes must observe both distinct revisions."""
    runs = []
    pins = {path: sha256_file(path) for path in probes.values()}
    for side, (library, revision) in libraries.items():
        adjacent = workspace / side
        adjacent.mkdir()
        dest = adjacent / LIBRARIES[target.platform]
        digest = snapshot(library, dest, digest=sha256_file(library))
        check_image(dest, target, library=True)
        for name, path in probes.items():
            image = adjacent / f"{name}.exe"
            host_digest = snapshot(path, image, digest=pins[path])
            check_image(image, target, library=False)
            image.chmod(0o700)
            run(
                image,
                str(revision),
                cwd=adjacent,
                timeout=20,
                expected=f"revision {revision}\n",
            )
            if sha256_file(dest) != digest or sha256_file(image) != host_digest:
                raise ValueError(f"image changed while replaying {name} against {side}")
            runs.append(
                {
                    "host": name,
                    "host_sha256": host_digest,
                    "library": side,
                    "library_sha256": digest,
                    "revision": revision,
                }
            )
    return runs


def verify(args: argparse.Namespace, work: Path) -> dict[str, object]:
    current = args.binary.resolve(strict=True)
    target = native_target(current)
    if args.mode != "same-build" and args.target != target.target:
        raise ValueError(
            f"requested target {args.target} differs from compiler {target.target}"
        )
    prior, fresh = work / "prior", work / "fresh"
    prior.mkdir()
    fresh.mkdir()
    filename = LIBRARIES[target.platform]
    version = read_repo_version(ROOT)
    report: dict[str, object] = {
        "mode": args.mode,
        "target": target.target,
        "current_compiler_sha256": sha256_file(current),
        "current_version": version,
    }
    old_hosts = {}
    if args.mode == "retained":
        revision = args.revision
        path, digest = args.library
        if Path(path).name != filename:
            raise ValueError(f"expected library name {filename}")
        snapshot(Path(path), prior / filename, digest=digest)
        check_image(prior / filename, target, library=True)
        if args.c11_host:
            pair = {
                dialect: (Path(source), pin)
                for dialect, (source, pin) in zip(
                    LANGUAGES, (args.c11_host, args.cpp20_host), strict=True
                )
            }
            old_hosts = stage_hosts(pair, prior, target)
        report["prior_library_origin"] = "retained-binary"
        report["prior_host_origin"] = "retained-binary" if old_hosts else "absent"
    else:
        revision = 1
        compiler = current
        if args.mode == "release":
            if version_number(args.version) >= version_number(version):
                raise ValueError("release must be older than the current version")
            compiler = release_compiler(
                args.directory,
                target,
                args.version,
                args.source_commit,
                args.archive_sha256,
                args.trusted_root,
                work,
            )
            report.update(
                {
                    "release_version": args.version,
                    "release_commit": args.source_commit,
                    "archive_sha256": args.archive_sha256,
                    "release_compiler_sha256": sha256_file(compiler),
                    "checksums_sha256": sha256_file(work / "SHA256SUMS.txt"),
                    "trusted_root_sha256": sha256_file(work / "trusted_root.jsonl"),
                }
            )
        build(compiler, prior, revision)
        check_image(prior / filename, target, library=True)
        old_hosts = hosts(prior, target)
        report["prior_library_origin"] = (
            "built-with-attested-compiler"
            if args.mode == "release"
            else "built-with-current-compiler"
        )
        report["prior_host_origin"] = "rebuilt-from-source"

    run(current, "--version", cwd=fresh, timeout=20, expected=f"nebula v{version}\n")
    new_revision = 2 if revision == 1 else 1
    build(current, fresh, new_revision)
    check_image(fresh / filename, target, library=True)
    probes = {f"prior-{lang}": path for lang, path in old_hosts.items()}
    probes.update(
        {f"fresh-{lang}": path for lang, path in hosts(fresh, target).items()}
    )
    libraries = {
        "old": (prior / filename, revision),
        "new": (fresh / filename, new_revision),
    }
    report["runs"] = matrix(work, target, probes, libraries)
    return report


def main() -> int:
    args = parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="abi-replay-") as temporary:
            report = verify(args, Path(temporary).resolve())
    except InvocationError as exc:
        print(f"ABI replay infrastructure error: {exc}", file=sys.stderr)
        return INFRASTRUCTURE_ERROR_RETURN_CODE
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile, EOFError) as exc:
        print(f"ABI replay failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
