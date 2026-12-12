"""Native, release, SBOM, and attestation artifact metadata adaptation."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Mapping

from .adapter_io import InventoriedSourceReader
from .adapter_models import MetadataRecord, WorkflowJobDefinition
from .adapter_release_metadata import release_manifest_record
from .adapter_validation import fail, required_string, strict_json
from .inventory_types import InventoryError
from .models import ExecutionState, SourceCategory, SourceInventoryEntry


def artifact_records(
    reader: InventoriedSourceReader,
    entries: tuple[SourceInventoryEntry, ...],
    jobs: tuple[WorkflowJobDefinition, ...],
) -> tuple[MetadataRecord, ...]:
    """Build records for local metadata and unavailable workflow artifacts."""

    records = [
        parse_artifact_metadata(reader, entry)
        for entry in entries
        if entry.category is SourceCategory.ARTIFACT
        and _metadata_candidate(str(entry.path))
    ]
    available_names = {PurePosixPath(item.source_path).name for item in records}
    for job in jobs:
        for artifact in job.artifacts:
            if artifact.name in available_names:
                continue
            records.append(
                MetadataRecord(
                    source_path=job.workflow_path,
                    metadata_kind="WorkflowArtifactDefinition",
                    identity=f"{job.job_id}:{artifact.name}",
                    fields=artifact.paths,
                    execution_state=ExecutionState.UNAVAILABLE,
                    execution_detail=(
                        "workflow defines this remote asset, but no bound current-execution "
                        "artifact metadata is available in the inventory"
                    ),
                )
            )
    return tuple(
        sorted(
            records,
            key=lambda item: (item.metadata_kind, item.identity, item.source_path),
        )
    )


def parse_artifact_metadata(
    reader: InventoriedSourceReader, entry: SourceInventoryEntry
) -> MetadataRecord:
    """Parse metadata without building or verifying the referenced artifact payload."""

    path = str(entry.path)
    name = PurePosixPath(path).name
    lower_name = name.lower()
    payload = reader.read(entry)
    if lower_name.endswith(".nebmeta"):
        return _native_metadata_record(path, name, payload)
    if lower_name.endswith(".intoto.jsonl"):
        return _attestation_bundle_record(path, name, payload)

    try:
        text = payload.decode("utf-8", errors="strict")
    except UnicodeError as error:
        raise InventoryError(
            "INV-ARTIFACT-METADATA-DECODE",
            "artifact metadata is not valid UTF-8",
            operation="parse-artifact-metadata",
            path=path,
        ) from error
    document = strict_json(
        text, "INV-ARTIFACT-METADATA-PARSE", "parse-artifact-metadata", path
    )
    if not isinstance(document, dict):
        fail(
            "INV-ARTIFACT-METADATA-SCHEMA",
            "artifact metadata root must be an object",
            "validate-artifact-metadata",
            path,
        )
    if lower_name == "release-manifest.json":
        return release_manifest_record(path, document)
    if lower_name.endswith(".spdx.json"):
        return _spdx_record(path, name, document)
    if lower_name.endswith(".intoto.json"):
        return MetadataRecord(
            source_path=path,
            metadata_kind="InTotoStatement",
            identity=name,
            fields=tuple(sorted(str(key) for key in document)),
            execution_state=ExecutionState.NOT_RUN,
            execution_detail=(
                "attestation statement was hash-bound and parsed; it was not produced or "
                "verified by this adapter"
            ),
        )
    fail(
        "INV-ARTIFACT-METADATA-SCHEMA",
        "unrecognized artifact metadata kind",
        "validate-artifact-metadata",
        path,
    )


def _metadata_candidate(path: str) -> bool:
    name = PurePosixPath(path).name.lower()
    return (
        name == "release-manifest.json"
        or name.endswith(".nebmeta")
        or name.endswith(".spdx.json")
        or name.endswith(".intoto.json")
        or name.endswith(".intoto.jsonl")
    )


def _native_metadata_record(path: str, name: str, payload: bytes) -> MetadataRecord:
    try:
        text = payload.decode("utf-8", errors="strict")
    except UnicodeError as error:
        raise InventoryError(
            "INV-ARTIFACT-METADATA-DECODE",
            "native artifact metadata is not valid UTF-8",
            operation="parse-artifact-metadata",
            path=path,
        ) from error
    values: dict[str, str] = {}
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)=(.*)", stripped)
        if match is None:
            fail(
                "INV-ARTIFACT-METADATA-SCHEMA",
                f"invalid native metadata field at line {line_number}",
                "parse-artifact-metadata",
                path,
            )
        key, value = match.groups()
        if key in values:
            fail(
                "INV-ARTIFACT-METADATA-DUPLICATE",
                f"duplicate native metadata field: {key}",
                "parse-artifact-metadata",
                path,
            )
        values[key] = value
    if not values:
        fail(
            "INV-ARTIFACT-METADATA-SCHEMA",
            "native artifact metadata is empty",
            "parse-artifact-metadata",
            path,
        )
    identity = next(
        (values[key] for key in ("artifact", "artifact_name", "name") if values.get(key)),
        name,
    )
    return MetadataRecord(
        source_path=path,
        metadata_kind=values.get("artifact_kind", "NativeArtifactMetadata"),
        identity=identity,
        fields=tuple(sorted(values)),
        execution_state=ExecutionState.NOT_RUN,
        execution_detail=(
            "artifact metadata was hash-bound and parsed; the producing command was not "
            "executed by this adapter"
        ),
    )


def _attestation_bundle_record(
    path: str, name: str, payload: bytes
) -> MetadataRecord:
    try:
        text = payload.decode("utf-8", errors="strict")
    except UnicodeError as error:
        raise InventoryError(
            "INV-ARTIFACT-METADATA-DECODE",
            "attestation metadata is not valid UTF-8",
            operation="parse-artifact-metadata",
            path=path,
        ) from error
    documents: list[object] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        documents.append(
            strict_json(
                line,
                "INV-ARTIFACT-METADATA-PARSE",
                f"parse-attestation-line-{line_number}",
                path,
            )
        )
    if not documents or not all(isinstance(item, dict) for item in documents):
        fail(
            "INV-ARTIFACT-METADATA-SCHEMA",
            "attestation JSONL must contain one or more JSON objects",
            "validate-attestation-metadata",
            path,
        )
    return MetadataRecord(
        source_path=path,
        metadata_kind="InTotoAttestationBundle",
        identity=name,
        fields=tuple(sorted({str(key) for item in documents for key in item})),
        execution_state=ExecutionState.NOT_RUN,
        execution_detail=(
            "attestation history was hash-bound and parsed; no attestation was produced "
            "or verified by this adapter"
        ),
    )


def _spdx_record(
    path: str, name: str, document: Mapping[str, object]
) -> MetadataRecord:
    spdx_version = required_string(
        document, "spdxVersion", "INV-ARTIFACT-METADATA-SCHEMA", path
    )
    document_id = required_string(
        document, "SPDXID", "INV-ARTIFACT-METADATA-SCHEMA", path
    )
    identifiers = {document_id}
    for collection in ("packages", "files"):
        rows = document.get(collection, [])
        if not isinstance(rows, list):
            fail(
                "INV-ARTIFACT-METADATA-SCHEMA",
                f"SPDX {collection} must be a list",
                "validate-spdx-metadata",
                path,
            )
        for row in rows:
            if not isinstance(row, dict):
                fail(
                    "INV-ARTIFACT-METADATA-SCHEMA",
                    f"SPDX {collection} entries must be objects",
                    "validate-spdx-metadata",
                    path,
                )
            identifier = required_string(
                row, "SPDXID", "INV-ARTIFACT-METADATA-SCHEMA", path
            )
            if identifier in identifiers:
                fail(
                    "INV-ARTIFACT-METADATA-DUPLICATE",
                    f"duplicate SPDX identifier: {identifier}",
                    "validate-spdx-metadata",
                    path,
                )
            identifiers.add(identifier)
    relationships = document.get("relationships", [])
    if not isinstance(relationships, list):
        fail(
            "INV-ARTIFACT-METADATA-SCHEMA",
            "SPDX relationships must be a list",
            "validate-spdx-metadata",
            path,
        )
    for relationship in relationships:
        if not isinstance(relationship, dict):
            fail(
                "INV-ARTIFACT-METADATA-SCHEMA",
                "SPDX relationships must be objects",
                "validate-spdx-metadata",
                path,
            )
        for key in ("spdxElementId", "relatedSpdxElement"):
            reference = required_string(
                relationship, key, "INV-ARTIFACT-METADATA-SCHEMA", path
            )
            if reference not in identifiers and reference not in {"NONE", "NOASSERTION"}:
                fail(
                    "INV-ARTIFACT-METADATA-REFERENCE",
                    f"SPDX relationship references unknown identifier {reference}",
                    "validate-spdx-metadata",
                    path,
                )
    return MetadataRecord(
        source_path=path,
        metadata_kind="SPDX",
        identity=name,
        fields=tuple(sorted(identifiers)),
        execution_state=ExecutionState.NOT_RUN,
        execution_detail=(
            f"{spdx_version} metadata was hash-bound and parsed; the SBOM subject was not "
            "built or fetched by this adapter"
        ),
    )


__all__ = ["artifact_records", "parse_artifact_metadata"]
