"""Public facade for fail-closed repository evidence adaptation."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tomllib
import typing as _typing

# Keep the original dataclasses imports visible to static type checkers.
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from . import gate_registry_schema as _gate_schema
from . import inventory as _inventory
from . import models as _models
from .adapter_artifact_metadata import artifact_records
from .adapter_case_registry import parse_case_manifest, parse_repository_gate_registry
from .adapter_io import (
    InventoriedSourceReader,
    index_inventory,
    resolve_repository_root,
)
from .adapter_models import (
    AdapterBundle,
    CaseManifest,
    MetadataRecord,
    WorkflowArtifactDefinition,
    WorkflowJobDefinition,
)
from .adapter_release_metadata import release_records
from .adapter_validation import fail, reject_duplicate_values
from .adapter_workflows import parse_workflow
from .current_evidence import CurrentEvidenceResolver, direct_source_categories
from .gate_registry_schema import GateDefinition, SourceDocumentMapping
from .models import SourceCategory, SourceInventoryEntry

# Direct imports retain these names outside the curated __all__ list.
Any = _typing.Any
Iterable = _typing.Iterable
Mapping = _typing.Mapping
GATE_REGISTRY_VERSION = _gate_schema.GATE_REGISTRY_VERSION
InventoryError = _inventory.InventoryError
ExecutionState = _models.ExecutionState


class RepositoryEvidenceAdapter:
    """Adapt a Task 3.1 inventory without executing commands or consulting CI APIs."""

    def adapt(
        self, repo_root: Path, inventory: Iterable[SourceInventoryEntry]
    ) -> AdapterBundle:
        """Parse repository definitions and metadata into an immutable bundle."""

        root = resolve_repository_root(repo_root)
        entries = tuple(inventory)
        by_path = index_inventory(entries)
        reader = InventoriedSourceReader(root)

        case_entries = tuple(
            entry
            for entry in entries
            if entry.category is SourceCategory.TEST
            and PurePosixPath(str(entry.path)).name == "case.toml"
        )
        if not case_entries:
            fail(
                "INV-CASE-MISSING",
                "no case.toml manifests are present in inventory",
                "discover-case-manifests",
            )
        cases = tuple(
            sorted(
                (parse_case_manifest(reader, item) for item in case_entries),
                key=lambda item: item.case_id,
            )
        )
        reject_duplicate_values(
            (item.case_id for item in cases),
            "INV-CASE-DUPLICATE",
            "case ID",
            "validate-case-references",
        )
        case_ids = frozenset(item.case_id for item in cases)

        registry_entry = by_path.get("docs/universeos/gate_registry.md")
        if (
            registry_entry is None
            or registry_entry.category is not SourceCategory.GATE_REGISTRY
        ):
            fail(
                "INV-GATE-MISSING",
                "gate registry is absent from inventory",
                "locate-gate-registry",
            )
        registry = parse_repository_gate_registry(
            reader, registry_entry, case_ids, by_path
        )

        workflow_entries = tuple(
            item
            for item in entries
            if item.category
            in {SourceCategory.CI_WORKFLOW, SourceCategory.RELEASE_WORKFLOW}
        )
        if not workflow_entries:
            fail(
                "INV-WORKFLOW-MISSING",
                "no CI or release workflows are present in inventory",
                "locate-workflows",
            )
        jobs = tuple(
            sorted(
                (
                    job
                    for entry in workflow_entries
                    for job in parse_workflow(reader, entry)
                ),
                key=lambda item: (item.workflow_path, item.job_id),
            )
        )

        release_metadata = release_records(reader, entries)
        artifact_metadata = artifact_records(reader, entries, jobs)
        try:
            CurrentEvidenceResolver(
                registry.current_evidence_bindings
            ).validate_repository_subjects(
                direct_source_subject_ids=(
                    str(entry.path)
                    for entry in entries
                    if entry.inspected
                    and entry.category in direct_source_categories()
                ),
            )
        except (TypeError, ValueError) as error:
            fail(
                "INV-GATE-REFERENCE",
                str(error),
                "validate-current-evidence-subjects",
                str(registry_entry.path),
            )
        return AdapterBundle(
            gate_registry_version=registry.version,
            gates=registry.gates,
            domain_gate_mappings=registry.domain_gate_mappings,
            source_mappings=registry.source_mappings,
            current_evidence_bindings=registry.current_evidence_bindings,
            cases=cases,
            workflow_jobs=jobs,
            release_metadata=release_metadata,
            artifact_metadata=artifact_metadata,
        )


def adapt_repository_evidence(
    repo_root: Path, inventory: Iterable[SourceInventoryEntry]
) -> AdapterBundle:
    """Parse repository definitions and metadata without commands or network access."""

    return RepositoryEvidenceAdapter().adapt(repo_root, inventory)


__all__ = [
    "AdapterBundle",
    "CaseManifest",
    "GateDefinition",
    "MetadataRecord",
    "RepositoryEvidenceAdapter",
    "SourceDocumentMapping",
    "WorkflowArtifactDefinition",
    "WorkflowJobDefinition",
    "adapt_repository_evidence",
]
