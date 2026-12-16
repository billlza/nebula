"""Load, parse, schema-check, digest-check, and bind final artifacts."""

from __future__ import annotations

import json
import os
import stat
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from .artifact_profile import (
    MAX_FINAL_ARTIFACT_BYTES,
    MAX_FINAL_ARTIFACT_SET_BYTES,
)
from .final_validation_contract import (
    FV_ARTIFACT_CORRUPT,
    FV_ARTIFACT_MISSING,
    FV_DIGEST_MISMATCH,
    FV_DIGEST_SIZE_MISMATCH,
    FV_MANIFEST_SELF_DIGEST,
    FV_MANIFEST_UNKNOWN_ARTIFACT,
    FV_REVISION_MISMATCH,
    FV_SCHEMA_INVALID,
    FV_SCHEMA_VALIDATION,
    REQUIRED_ARTIFACTS,
    FindingSink,
)
from .final_validation_model import check_self_validation
from .json_renderer import (
    ASSESSMENT_JSON_ARTIFACT_NAME,
    ASSESSMENT_SCHEMA_ARTIFACT_NAME,
    assessment_json_schema,
)
from .manifest import (
    DIGEST_ALGORITHM,
    MANIFEST_ARTIFACT_NAME,
    MANIFEST_SCHEMA_VERSION,
    artifact_digest,
)
from .serialization import load_json_document
from .snapshot_directories import read_snapshot_chunks as _read_snapshot_chunks

_REVISION_FIELD_PAIRS: tuple[tuple[str, str], ...] = (
    ("repositoryRootId", "repositoryRootId"),
    ("commitId", "commitId"),
    ("fingerprintAlgorithm", "fingerprintAlgorithm"),
    ("worktreeFingerprint", "worktreeFingerprint"),
    ("trackedDiffHash", "trackedDiffHash"),
    ("untrackedPathSetHash", "untrackedPathSetHash"),
)


def _identity(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_uid,
        value.st_gid,
        value.st_nlink,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


def _read_descriptor(descriptor: int, name: str) -> tuple[bytes, os.stat_result]:
    opened = os.fstat(descriptor)
    if not stat.S_ISREG(opened.st_mode):
        raise OSError(f"artifact is not a regular file: {name}")
    if opened.st_size > MAX_FINAL_ARTIFACT_BYTES:
        raise OSError(
            f"artifact exceeds {MAX_FINAL_ARTIFACT_BYTES} bytes: {name}"
        )
    payload = bytearray()
    for chunk in _read_snapshot_chunks(descriptor, opened.st_size):
        payload.extend(chunk)
    after = os.fstat(descriptor)
    if len(payload) > MAX_FINAL_ARTIFACT_BYTES or after.st_size > MAX_FINAL_ARTIFACT_BYTES:
        raise OSError(
            f"artifact grew beyond {MAX_FINAL_ARTIFACT_BYTES} bytes: {name}"
        )
    if _identity(opened) != _identity(after) or len(payload) != after.st_size:
        raise OSError(f"artifact changed while being read: {name}")
    return bytes(payload), opened


def _read_relative(directory_fd: int, name: str) -> bytes:
    flags = (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    before = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    descriptor = os.open(name, flags, dir_fd=directory_fd)
    try:
        payload, opened = _read_descriptor(descriptor, name)
        current = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    finally:
        os.close(descriptor)
    if not stat.S_ISREG(before.st_mode) or len(
        {_identity(before), _identity(opened), _identity(current)}
    ) != 1:
        raise OSError(f"artifact path changed or is not a regular file: {name}")
    return payload


def _read_path(directory: Path, name: str) -> bytes:
    path = directory / name
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise OSError(f"artifact is not a regular file: {name}")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOINHERIT", 0)
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    descriptor = os.open(path, flags)
    try:
        payload, opened = _read_descriptor(descriptor, name)
        current = path.lstat()
    finally:
        os.close(descriptor)
    if len({_identity(before), _identity(opened), _identity(current)}) != 1:
        raise OSError(f"artifact path changed while being read: {name}")
    return payload


def _record_load_error(name: str, error: OSError, sink: FindingSink) -> None:
    missing = isinstance(error, FileNotFoundError)
    sink.add(
        FV_ARTIFACT_MISSING if missing else FV_ARTIFACT_CORRUPT,
        ("14.1",),
        (name,),
        f"missing artifact {name}"
        if missing
        else f"unreadable artifact {name}: {error}",
    )


def load_artifacts(directory: Path, sink: FindingSink) -> dict[str, bytes]:
    raw: dict[str, bytes] = {}
    total_bytes = 0
    directory_fd = -1
    if (
        sys.platform != "win32"
        and hasattr(os, "O_DIRECTORY")
        and hasattr(os, "O_NOFOLLOW")
        and os.open in os.supports_dir_fd
        and os.stat in os.supports_dir_fd
        and os.stat in os.supports_follow_symlinks
    ):
        try:
            directory_fd = os.open(
                directory,
                os.O_RDONLY
                | os.O_CLOEXEC
                | os.O_DIRECTORY
                | os.O_NOFOLLOW
                | getattr(os, "O_NONBLOCK", 0),
            )
        except OSError as error:
            for name in REQUIRED_ARTIFACTS:
                _record_load_error(name, error, sink)
            return raw
    try:
        for name in REQUIRED_ARTIFACTS:
            try:
                content = (
                    _read_relative(directory_fd, name)
                    if directory_fd >= 0
                    else _read_path(directory, name)
                )
                total_bytes += len(content)
                if total_bytes > MAX_FINAL_ARTIFACT_SET_BYTES:
                    raise OSError(
                        "artifact set exceeds "
                        f"{MAX_FINAL_ARTIFACT_SET_BYTES} bytes"
                    )
                raw[name] = content
            except OSError as error:
                _record_load_error(name, error, sink)
    finally:
        if directory_fd >= 0:
            os.close(directory_fd)
    return raw


def parse_json(content: bytes, name: str, sink: FindingSink) -> dict[str, Any] | None:
    try:
        value = load_json_document(content)
    except (ValueError, RecursionError) as error:
        sink.add(FV_ARTIFACT_CORRUPT, ("14.1", "14.3"), (name,), f"invalid JSON: {error}")
        return None
    if not isinstance(value, dict):
        sink.add(FV_ARTIFACT_CORRUPT, ("14.1", "14.3"), (name,), "expected a JSON object")
        return None
    return value


def check_schema(document: Any, schema: Any, sink: FindingSink) -> None:
    # The schema is itself a published artifact. Validate with the versioned
    # renderer contract, never with instructions taken from the input set.
    expected = assessment_json_schema()
    # JSON has distinct boolean and integer types even though Python
    # dictionary equality equates True with 1.
    if schema != expected or json.dumps(schema, sort_keys=True) != json.dumps(
        expected, sort_keys=True
    ):
        sink.add(
            FV_SCHEMA_INVALID,
            ("14.1", "14.3"),
            (ASSESSMENT_SCHEMA_ARTIFACT_NAME,),
            "published schema differs from the supported assessment schema",
        )

    Draft202012Validator.check_schema(expected)
    validator = Draft202012Validator(expected)
    errors = sorted(
        validator.iter_errors(document),
        key=lambda error: list(error.absolute_path),
    )
    for error in errors:
        location = "/".join(str(part) for part in error.absolute_path) or "(root)"
        sink.add(
            FV_SCHEMA_VALIDATION,
            ("14.1", "14.3"),
            (ASSESSMENT_JSON_ARTIFACT_NAME, location),
            error.message,
        )


def check_manifest_digests(
    manifest: Any, raw: Mapping[str, bytes], sink: FindingSink
) -> None:
    if not isinstance(manifest, Mapping):
        sink.add(FV_ARTIFACT_CORRUPT, ("14.7",), (MANIFEST_ARTIFACT_NAME,), "invalid manifest")
        return
    if (
        manifest.get("schemaVersion") != MANIFEST_SCHEMA_VERSION
        or manifest.get("digestAlgorithm") != DIGEST_ALGORITHM
    ):
        sink.add(
            FV_ARTIFACT_CORRUPT,
            ("14.7",),
            (MANIFEST_ARTIFACT_NAME,),
            "unknown manifest version or digest algorithm",
        )

    entries = manifest.get("artifacts")
    if not isinstance(entries, list):
        sink.add(
            FV_ARTIFACT_CORRUPT,
            ("14.7",),
            (MANIFEST_ARTIFACT_NAME,),
            "manifest has no artifacts list",
        )
        return

    # Bound digest work by the fixed artifact set, including on duplicates.
    expected = set(REQUIRED_ARTIFACTS) - {MANIFEST_ARTIFACT_NAME}
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, Mapping) or not isinstance(entry.get("name"), str):
            sink.add(FV_ARTIFACT_CORRUPT, ("14.7",), (MANIFEST_ARTIFACT_NAME,), "invalid entry")
            return
        name = entry["name"]
        if name == MANIFEST_ARTIFACT_NAME:
            sink.add(
                FV_MANIFEST_SELF_DIGEST,
                ("14.7",),
                (MANIFEST_ARTIFACT_NAME,),
                "manifest must never digest itself",
            )
            return
        if name not in expected or name not in raw:
            sink.add(
                FV_MANIFEST_UNKNOWN_ARTIFACT,
                ("14.7",),
                (name,),
                "manifest references an unknown artifact",
            )
            return
        if name in seen:
            sink.add(FV_ARTIFACT_CORRUPT, ("14.7",), (name,), "duplicate manifest entry")
            return
        seen.add(name)
        content = raw[name]
        if entry.get("sha256") != artifact_digest(content):
            sink.add(
                FV_DIGEST_MISMATCH,
                ("9.7", "14.7"),
                (name,),
                "manifest digest differs from the on-disk SHA-256 digest",
            )
        size = entry.get("sizeBytes")
        if not isinstance(size, int) or isinstance(size, bool) or size != len(content):
            sink.add(
                FV_DIGEST_SIZE_MISMATCH,
                ("14.7",),
                (name,),
                "manifest size is missing, invalid or differs from the artifact",
            )
    if missing := expected - seen:
        sink.add(
            FV_ARTIFACT_CORRUPT,
            ("14.7",),
            tuple(sorted(missing)),
            "manifest does not cover all required artifacts",
        )


def check_revision_binding(
    model: Mapping[str, Any], manifest: Any, sink: FindingSink
) -> None:
    if not isinstance(manifest, Mapping):
        return
    manifest_revision = manifest.get("revision")
    model_revision = model.get("revision")
    if not isinstance(manifest_revision, Mapping) or not isinstance(
        model_revision, Mapping
    ):
        sink.add(
            FV_REVISION_MISMATCH,
            ("1.1", "14.7"),
            (MANIFEST_ARTIFACT_NAME,),
            "manifest or model revision is missing",
        )
        return
    for manifest_key, model_key in _REVISION_FIELD_PAIRS:
        manifest_value = manifest_revision.get(manifest_key)
        model_value = model_revision.get(model_key)
        if (
            not isinstance(manifest_value, str)
            or not manifest_value.strip()
            or manifest_value != model_value
        ):
            sink.add(
                FV_REVISION_MISMATCH,
                ("1.1", "14.7"),
                (MANIFEST_ARTIFACT_NAME, manifest_key),
                f"missing or inconsistent revision field: {manifest_key}",
            )


__all__ = [
    "MAX_FINAL_ARTIFACT_BYTES",
    "MAX_FINAL_ARTIFACT_SET_BYTES",
    "check_manifest_digests",
    "check_revision_binding",
    "check_schema",
    "check_self_validation",
    "load_artifacts",
    "parse_json",
]
