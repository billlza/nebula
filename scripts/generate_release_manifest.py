from __future__ import annotations

import argparse
import hashlib
import shutil
import tempfile
from pathlib import Path

from release_lib import (
    SUPPORTED_TARGETS,
    archive_name,
    backend_sdk_archive_name,
    github_release_base_url,
    read_release_repository,
    read_repo_version,
    repo_root_from,
    sha256_file,
    utc_now_iso,
)
from release_manifest import canonical_manifest_sha, checksum_bytes, manifest_bytes


def _stabilize_manifest_size(payload: dict) -> None:
    # A larger size field can itself add a decimal digit to the encoded size.
    record = payload["metadata"]["manifest"]
    for _ in range(5):
        size = len(manifest_bytes(payload))
        if record["size"] == size:
            return
        record["size"] = size
    raise ValueError("release manifest size did not stabilize")


def _replace_pair(staged_sums: Path, sums: Path, staged_manifest: Path, manifest: Path) -> None:
    # Both files are fully written before publishing. Each rename stays on its
    # destination filesystem. Restore the first file on a failed second rename.
    backup = staged_sums.parent / "previous"
    had_sums = sums.exists()
    if had_sums:
        shutil.copy2(sums, backup)
    staged_sums.replace(sums)
    try:
        staged_manifest.replace(manifest)
    except OSError as publish_error:
        try:
            if had_sums:
                backup.replace(sums)
            else:
                sums.unlink()
        except OSError as rollback_error:
            raise OSError(f"{publish_error}; checksum rollback failed: {rollback_error}") from rollback_error
        raise


def _publish_metadata(
    sums: Path, checksums: bytes, manifest: Path, contents: bytes, input_names: set[str],
) -> None:
    for path in (sums, manifest):
        if not path.parent.is_dir() or path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"invalid release metadata destination: {path}")
    if sums.exists() and manifest.exists() and sums.samefile(manifest):
        raise ValueError("checksums and manifest must be different files")
    names = [*input_names, sums.name, manifest.name]
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("release inputs and outputs require distinct file names")
    with (
        tempfile.TemporaryDirectory(dir=sums.parent) as sums_dir,
        tempfile.TemporaryDirectory(dir=manifest.parent) as manifest_dir,
    ):
        staged_sums = Path(sums_dir) / "checksums"
        staged_manifest = Path(manifest_dir) / "manifest"
        staged_sums.write_bytes(checksums)
        staged_manifest.write_bytes(contents)
        _replace_pair(staged_sums, sums, staged_manifest, manifest)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Generate Nebula release checksums and manifest")
    p.add_argument("--artifact-dir", required=True)
    p.add_argument("--checksums-out", required=True)
    p.add_argument("--manifest-out", required=True)
    p.add_argument("--base-url", default="")
    p.add_argument("--require-all", choices=["on", "off"], default="off")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    repo_root = repo_root_from(Path(__file__))
    version = read_repo_version(repo_root)
    repository = read_release_repository(repo_root)
    artifact_dir = Path(args.artifact_dir).resolve()
    checksums_out = Path(args.checksums_out).absolute()
    manifest_out = Path(args.manifest_out).absolute()
    base_url = args.base_url or github_release_base_url(repository, version)

    assets = []
    missing = []
    for target_name, target in SUPPORTED_TARGETS.items():
        name = archive_name(version, target)
        path = artifact_dir / name
        if not path.exists():
            missing.append(name)
            continue
        assets.append(
            {
                "name": name,
                "target": target_name,
                "platform": target.platform,
                "arch": target.arch,
                "archive": target.archive_kind,
                "size": path.stat().st_size,
                "sha256": sha256_file(path),
                "url": f"{base_url.rstrip('/')}/{name}",
            }
        )

    backend_sdks = []
    backend_sdk_name = backend_sdk_archive_name(version)
    backend_sdk_path = artifact_dir / backend_sdk_name
    if backend_sdk_path.exists():
        backend_sdks.append(
            {
                "name": backend_sdk_name,
                "target": "linux-x86_64",
                "platform": "linux",
                "arch": "x86_64",
                "kind": "backend-sdk",
                "archive": "tar.gz",
                "size": backend_sdk_path.stat().st_size,
                "sha256": sha256_file(backend_sdk_path),
                "url": f"{base_url.rstrip('/')}/{backend_sdk_name}",
            }
        )
    elif args.require_all == "on":
        missing.append(backend_sdk_name)

    if args.require_all == "on" and missing:
        raise SystemExit("missing release artifacts: " + ", ".join(sorted(missing)))

    sboms = []
    for item in [*assets, *backend_sdks]:
        sbom_name = item["name"].replace(".tar.gz", ".spdx.json").replace(".zip", ".spdx.json")
        sbom_path = artifact_dir / sbom_name
        if not sbom_path.exists():
            continue
        sboms.append(
            {
                "name": sbom_name,
                "subject": item["name"],
                "size": sbom_path.stat().st_size,
                "sha256": sha256_file(sbom_path),
                "url": f"{base_url.rstrip('/')}/{sbom_name}",
            }
        )

    attestations = []
    for path in sorted(artifact_dir.glob("*.intoto.jsonl")):
        attestations.append(
            {
                "name": path.name,
                "size": path.stat().st_size,
                "sha256": sha256_file(path),
                "url": f"{base_url.rstrip('/')}/{path.name}",
            }
        )

    notes_name = f"RELEASE_NOTES_v{version}.md"
    metadata = {
        "checksums": {
            "name": checksums_out.name,
            "url": f"{base_url.rstrip('/')}/{checksums_out.name}",
            "size": 0,
            "sha256": "",
        },
        "manifest": {
            "name": manifest_out.name,
            "url": f"{base_url.rstrip('/')}/{manifest_out.name}",
            "size": 0,
            "sha256": "",
        },
    }
    formula_path = artifact_dir / "nebula.rb"
    if formula_path.exists():
        metadata["homebrew_formula"] = {
            "name": "nebula.rb",
            "size": formula_path.stat().st_size,
            "sha256": sha256_file(formula_path),
            "url": f"{base_url.rstrip('/')}/nebula.rb",
        }
    notes_path = artifact_dir / notes_name
    if notes_path.exists():
        metadata["release_notes"] = {
            "name": notes_name,
            "size": notes_path.stat().st_size,
            "sha256": sha256_file(notes_path),
            "url": f"{base_url.rstrip('/')}/{notes_name}",
        }

    entries = [*assets, *backend_sdks, *sboms]
    entries.extend(metadata[key] for key in ("homebrew_formula", "release_notes") if key in metadata)
    digests = {item["name"]: item["sha256"] for item in entries}
    if len(digests) != len(entries):
        raise ValueError("duplicate release asset name")
    checksums = checksum_bytes(digests)
    metadata["checksums"]["size"] = len(checksums)
    metadata["checksums"]["sha256"] = hashlib.sha256(checksums).hexdigest()

    payload = {
        "version": version,
        "repository": repository,
        "generated_at_utc": utc_now_iso(),
        "artifacts": assets,
        "backend_sdks": backend_sdks,
        "sboms": sboms,
        "attestations": attestations,
        "metadata": metadata,
        "checksums": checksums_out.name,
    }
    payload["metadata"]["manifest"]["sha256"] = "0" * 64
    _stabilize_manifest_size(payload)
    payload["metadata"]["manifest"]["sha256"] = canonical_manifest_sha(payload)
    manifest = manifest_bytes(payload)
    if len(manifest) != metadata["manifest"]["size"]:
        raise ValueError("release manifest size changed after hashing")
    input_names = set(digests).union(item["name"] for item in attestations)
    _publish_metadata(checksums_out, checksums, manifest_out, manifest, input_names)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        raise SystemExit(f"release metadata generation failed: {exc}") from exc
