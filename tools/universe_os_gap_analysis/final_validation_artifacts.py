"""Load, parse, schema-check, digest-check, and bind final artifacts."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
from typing import Any, Mapping

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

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
    FV_MODEL_NOT_VALID,
    FV_REVISION_MISMATCH,
    FV_SCHEMA_INVALID,
    FV_SCHEMA_VALIDATION,
    FindingSink,
    REQUIRED_ARTIFACTS,
)
from .json_renderer import (
    ASSESSMENT_JSON_ARTIFACT_NAME,
    ASSESSMENT_SCHEMA_ARTIFACT_NAME,
)
from .manifest import MANIFEST_ARTIFACT_NAME, artifact_digest


_REVISION_FIELD_PAIRS: tuple[tuple[str, str], ...] = (
    ("repositoryRootId", "repositoryRootId"),
    ("commitId", "commitId"),
    ("fingerprintAlgorithm", "fingerprintAlgorithm"),
    ("worktreeFingerprint", "worktreeFingerprint"),
    ("trackedDiffHash", "trackedDiffHash"),
    ("untrackedPathSetHash", "untrackedPathSetHash"),
)
_READ_CHUNK_BYTES = 1024 * 1024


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
    while True:
        chunk = os.read(descriptor, _READ_CHUNK_BYTES)
        if not chunk:
            break
        payload.extend(chunk)
        if len(payload) > MAX_FINAL_ARTIFACT_BYTES:
            raise OSError(
                f"artifact grew beyond {MAX_FINAL_ARTIFACT_BYTES} bytes: {name}"
            )
    after = os.fstat(descriptor)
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
        os.name == "posix"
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


def parse_json(content: bytes, name: str, sink: FindingSink) -> Any:
    try:
        return json.loads(content.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        sink.add(
            FV_ARTIFACT_CORRUPT,
            ("14.1", "14.3"),
            (name,),
            f"invalid JSON: {error}",
        )
        return None


def check_schema(document: Any, schema: Any, sink: FindingSink) -> None:
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as error:
        sink.add(
            FV_SCHEMA_INVALID,
            ("14.1", "14.3"),
            (ASSESSMENT_SCHEMA_ARTIFACT_NAME,),
            f"schema is not a valid Draft 2020-12 schema: {error.message}",
        )
        return

    validator = Draft202012Validator(schema)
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


def check_self_validation(
    document: Mapping[str, Any], sink: FindingSink
) -> None:
    validation = document.get("validation")
    if not isinstance(validation, Mapping) or validation.get("valid") is not True:
        findings = []
        if isinstance(validation, Mapping):
            findings = validation.get("findings") or []
        refs = sorted(
            {
                str(ref)
                for finding in findings
                if isinstance(finding, Mapping)
                for ref in (finding.get("requirementRefs") or [])
            }
        )
        sink.add(
            FV_MODEL_NOT_VALID,
            tuple(refs) if refs else ("9.7",),
            (ASSESSMENT_JSON_ARTIFACT_NAME,),
            "embedded model validation state is not valid",
        )


def check_manifest_digests(
    manifest: Any, raw: Mapping[str, bytes], sink: FindingSink
) -> None:
    if not isinstance(manifest, Mapping):
        return
    entries = manifest.get("artifacts")
    if not isinstance(entries, list):
        sink.add(
            FV_ARTIFACT_CORRUPT,
            ("14.7",),
            (MANIFEST_ARTIFACT_NAME,),
            "manifest has no artifacts list",
        )
        return

    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        name = str(entry.get("name"))
        if name == MANIFEST_ARTIFACT_NAME:
            sink.add(
                FV_MANIFEST_SELF_DIGEST,
                ("14.7",),
                (MANIFEST_ARTIFACT_NAME,),
                "manifest must never digest itself",
            )
            continue
        content = raw.get(name)
        if content is None:
            sink.add(
                FV_MANIFEST_UNKNOWN_ARTIFACT,
                ("14.7",),
                (name,),
                "manifest references an artifact that is not present",
            )
            continue
        expected_digest = str(entry.get("sha256"))
        actual_digest = artifact_digest(content)
        if expected_digest != actual_digest:
            sink.add(
                FV_DIGEST_MISMATCH,
                ("9.7", "14.7"),
                (name,),
                f"digest mismatch: manifest {expected_digest} vs on-disk {actual_digest}",
            )
        expected_size = entry.get("sizeBytes")
        if isinstance(expected_size, int) and expected_size != len(content):
            sink.add(
                FV_DIGEST_SIZE_MISMATCH,
                ("14.7",),
                (name,),
                f"size mismatch: manifest {expected_size} vs on-disk {len(content)}",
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
        manifest_value = str(manifest_revision.get(manifest_key))
        model_value = str(model_revision.get(model_key))
        if manifest_value != model_value:
            sink.add(
                FV_REVISION_MISMATCH,
                ("1.1", "14.7"),
                (MANIFEST_ARTIFACT_NAME, manifest_key),
                f"{manifest_key}: manifest {manifest_value!r} vs assessment {model_value!r}",
            )


__all__ = [
    "check_manifest_digests",
    "check_revision_binding",
    "check_schema",
    "check_self_validation",
    "load_artifacts",
    "MAX_FINAL_ARTIFACT_BYTES",
    "MAX_FINAL_ARTIFACT_SET_BYTES",
    "parse_json",
]
