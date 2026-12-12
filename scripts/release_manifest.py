"""Canonical release metadata and checks against a complete local bundle."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from release_lib import (
    SUPPORTED_TARGETS,
    archive_name,
    backend_sdk_archive_name,
    release_notes_name,
    sha256_file,
)


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str


def manifest_bytes(payload: dict[str, Any]) -> bytes:
    text = json.dumps(payload, indent=2, ensure_ascii=True, allow_nan=False) + "\n"
    return text.encode("utf-8")


def canonical_manifest_sha(payload: dict[str, Any]) -> str:
    # The on-disk size includes the digest. Its own field is empty only while hashing.
    metadata = payload["metadata"]
    record = {**metadata["manifest"], "sha256": ""}
    normalized = {**payload, "metadata": {**metadata, "manifest": record}}
    return hashlib.sha256(manifest_bytes(normalized)).hexdigest()


def checksum_bytes(digests: Mapping[str, str]) -> bytes:
    return "".join(f"{digests[name]}  {name}\n" for name in sorted(digests)).encode("utf-8")


def _unique_fields(items: list[tuple[str, Any]]) -> dict[str, Any]:
    record: dict[str, Any] = {}
    for key, value in items:
        if key in record:
            raise ValueError(f"duplicate manifest field {key!r}")
        record[key] = value
    return record


def _expected_sections(version: str) -> dict[str, dict[str, dict[str, str]]]:
    archives = {
        archive_name(version, target): {
            "target": name,
            "platform": target.platform,
            "arch": target.arch,
            "archive": target.archive_kind,
        }
        for name, target in SUPPORTED_TARGETS.items()
    }
    sdk = {
        backend_sdk_archive_name(version): {
            "target": "linux-x86_64",
            "platform": "linux",
            "arch": "x86_64",
            "archive": "tar.gz",
            "kind": "backend-sdk",
        }
    }
    sboms = {}
    attestations: dict[str, dict[str, str]] = {"SHA256SUMS.txt.intoto.jsonl": {}}
    for name in (*archives, *sdk):
        base = name.removesuffix(".tar.gz").removesuffix(".zip")
        sboms[f"{base}.spdx.json"] = {"subject": name}
        for role in ("provenance", "sbom"):
            attestations[f"{base}.{role}.intoto.jsonl"] = {}
    return {"artifacts": archives, "backend_sdks": sdk, "sboms": sboms, "attestations": attestations}


def _verify_file(
    directory: Path, name: str, record: dict[str, Any], results: list[CheckResult],
) -> str | None:
    path = directory / name
    if not path.is_file():
        results.append(CheckResult(f"manifest:file:{name}", False, "missing or not a regular file"))
        return None
    try:
        size = path.stat().st_size
        digest = sha256_file(path)
    except OSError as exc:
        results.append(CheckResult(f"manifest:file:{name}", False, str(exc)))
        return None
    declared_size = record.get("size")
    size_ok = type(declared_size) is int and declared_size == size
    results.append(CheckResult(f"manifest:size:{name}", size_ok, f"{declared_size} vs {size} bytes"))
    results.append(CheckResult(f"manifest:sha256:{name}", record.get("sha256") == digest, digest))
    return digest


def _check_section(
    directory: Path,
    label: str,
    items: object,
    expected: dict[str, dict[str, str]],
    results: list[CheckResult],
    checksummed: dict[str, str] | None,
) -> None:
    if not isinstance(items, list):
        results.append(CheckResult(label, False, "expected an array"))
        return
    seen: set[str] = set()
    errors: list[str] = []
    for index, record in enumerate(items):
        if not isinstance(record, dict) or not isinstance(record.get("name"), str):
            errors.append(f"entry {index} needs a file name")
            continue
        name = record["name"]
        if name not in expected:
            errors.append(f"unexpected file {name!r}")
            continue
        if name in seen:
            errors.append(f"duplicate file {name!r}")
            continue
        seen.add(name)
        for key, value in expected[name].items():
            if record.get(key) != value:
                errors.append(f"{name} requires {key}={value!r}")
        digest = _verify_file(directory, name, record, results)
        if digest is not None and checksummed is not None:
            checksummed[name] = digest
    errors.extend(f"missing {name}" for name in sorted(expected.keys() - seen))
    results.append(CheckResult(label, not errors, ", ".join(errors or sorted(seen))))


def _verify_checksums(
    directory: Path, payload: dict[str, Any], checksummed: dict[str, str],
) -> list[CheckResult]:
    path = directory / "SHA256SUMS.txt"
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return [CheckResult("manifest:checksums-meta", False, str(exc))]
    record = payload["metadata"].get("checksums")
    meta_ok = (
        isinstance(record, dict)
        and payload.get("checksums") == record.get("name") == path.name
        and type(record.get("size")) is int
        and record["size"] == len(raw)
        and record.get("sha256") == hashlib.sha256(raw).hexdigest()
    )
    contents_ok = raw.splitlines() == checksum_bytes(checksummed).splitlines()
    return [
        CheckResult("manifest:checksums-meta", meta_ok, path.name),
        CheckResult("manifest:checksums-content", contents_ok, f"expected {len(checksummed)} sorted SHA-256 entries"),
    ]


def verify_manifest(directory: Path, version: str, repository: str) -> list[CheckResult]:
    path = directory / "release-manifest.json"
    try:
        raw = path.read_bytes()
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        if not isinstance(payload, dict):
            raise TypeError("expected a JSON object")
        metadata = payload.get("metadata")
        if not isinstance(metadata, dict) or not isinstance(metadata.get("manifest"), dict):
            raise TypeError("metadata.manifest must be an object")
        canonical_sha = canonical_manifest_sha(payload)
    except (OSError, TypeError, ValueError, RecursionError) as exc:
        return [CheckResult("release-manifest", False, str(exc))]

    results = [
        CheckResult("manifest:version", payload.get("version") == version, str(payload.get("version"))),
        CheckResult("manifest:repository", payload.get("repository") == repository, str(payload.get("repository"))),
    ]
    digests: dict[str, str] = {}
    for section, expected in _expected_sections(version).items():
        _check_section(
            directory, "manifest:" + section.replace("_", "-"), payload.get(section), expected, results,
            None if section == "attestations" else digests,
        )
    for key, name in (("homebrew_formula", "nebula.rb"), ("release_notes", release_notes_name(version))):
        record = metadata.get(key)
        if not isinstance(record, dict) or record.get("name") != name:
            results.append(CheckResult(f"manifest:metadata:{key}", False, f"expected {name}"))
            continue
        digest = _verify_file(directory, name, record, results)
        if digest is not None:
            digests[name] = digest
    results.extend(_verify_checksums(directory, payload, digests))
    record = metadata["manifest"]
    size_ok = type(record.get("size")) is int and record["size"] == len(raw)
    results.extend((
        CheckResult("manifest:self-name", record.get("name") == path.name, path.name),
        CheckResult("manifest:self-size", size_ok, str(record.get("size"))),
        CheckResult("manifest:self-sha", record.get("sha256") == canonical_sha, canonical_sha),
    ))
    return results
