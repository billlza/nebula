"""Release-note and release-manifest metadata adaptation."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Mapping

from .adapter_io import InventoriedSourceReader
from .adapter_models import MetadataRecord
from .adapter_validation import fail, required_string
from .models import ExecutionState, SourceCategory, SourceInventoryEntry

_RELEASE_NOTE = re.compile(r"^RELEASE_NOTES_v(.+)\.md$", re.IGNORECASE)


def release_records(
    reader: InventoriedSourceReader,
    entries: tuple[SourceInventoryEntry, ...],
) -> tuple[MetadataRecord, ...]:
    """Build descriptive records for inventoried release-note history."""

    records: list[MetadataRecord] = []
    seen_versions: set[str] = set()
    for entry in entries:
        if entry.category is not SourceCategory.RELEASE_NOTES:
            continue
        source_path = str(entry.path)
        match = _RELEASE_NOTE.fullmatch(PurePosixPath(source_path).name)
        if not match:
            fail(
                "INV-RELEASE-METADATA-SCHEMA",
                "release note filename does not contain a version",
                "parse-release-metadata",
                source_path,
            )
        version = match.group(1)
        if version in seen_versions:
            fail(
                "INV-RELEASE-METADATA-DUPLICATE",
                f"duplicate release-note version: {version}",
                "parse-release-metadata",
                source_path,
            )
        seen_versions.add(version)
        if not reader.text(entry).strip():
            fail(
                "INV-RELEASE-METADATA-SCHEMA",
                "release note is empty",
                "parse-release-metadata",
                source_path,
            )
        records.append(
            MetadataRecord(
                source_path=source_path,
                metadata_kind="ReleaseNote",
                identity=version,
                fields=tuple(entry.stable_anchors),
                execution_state=ExecutionState.NOT_RUN,
                execution_detail=(
                    "release history was inspected; it is not a current execution result"
                ),
            )
        )
    return tuple(sorted(records, key=lambda item: (item.identity, item.source_path)))


def release_manifest_record(
    path: str, document: Mapping[str, object]
) -> MetadataRecord:
    """Validate a release manifest and return its descriptive record."""

    version = required_string(
        document, "version", "INV-RELEASE-METADATA-SCHEMA", path
    )
    names: set[str] = set()
    assets: set[str] = set()
    for collection in ("artifacts", "backend_sdks", "sboms", "attestations"):
        rows = document.get(collection)
        if not isinstance(rows, list):
            fail(
                "INV-RELEASE-METADATA-SCHEMA",
                f"release manifest {collection} must be a list",
                "validate-release-manifest",
                path,
            )
        for row in rows:
            if not isinstance(row, dict):
                fail(
                    "INV-RELEASE-METADATA-SCHEMA",
                    f"release manifest {collection} entries must be objects",
                    "validate-release-manifest",
                    path,
                )
            item_name = required_string(
                row, "name", "INV-RELEASE-METADATA-SCHEMA", path
            )
            if item_name in names:
                fail(
                    "INV-RELEASE-METADATA-DUPLICATE",
                    f"duplicate release asset metadata: {item_name}",
                    "validate-release-manifest",
                    path,
                )
            names.add(item_name)
            if collection in {"artifacts", "backend_sdks"}:
                assets.add(item_name)
            if collection == "sboms":
                subject = required_string(
                    row, "subject", "INV-RELEASE-METADATA-SCHEMA", path
                )
                if subject not in assets:
                    fail(
                        "INV-RELEASE-METADATA-REFERENCE",
                        f"SBOM {item_name} references unknown subject {subject}",
                        "validate-release-manifest",
                        path,
                    )
    metadata = document.get("metadata")
    if not isinstance(metadata, dict):
        fail(
            "INV-RELEASE-METADATA-SCHEMA",
            "release manifest metadata must be an object",
            "validate-release-manifest",
            path,
        )
    for key, value in metadata.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            fail(
                "INV-RELEASE-METADATA-SCHEMA",
                "release manifest metadata entries must be named objects",
                "validate-release-manifest",
                path,
            )
        metadata_name = required_string(
            value, "name", "INV-RELEASE-METADATA-SCHEMA", path
        )
        if metadata_name in names and key != "manifest":
            fail(
                "INV-RELEASE-METADATA-DUPLICATE",
                f"duplicate release metadata name: {metadata_name}",
                "validate-release-manifest",
                path,
            )
        names.add(metadata_name)
    return MetadataRecord(
        source_path=path,
        metadata_kind="ReleaseManifest",
        identity=version,
        fields=tuple(sorted(names)),
        execution_state=ExecutionState.NOT_RUN,
        execution_detail=(
            "release artifact history was hash-bound and parsed; assets were not fetched or "
            "verified as current execution evidence"
        ),
    )


__all__ = ["release_manifest_record", "release_records"]
