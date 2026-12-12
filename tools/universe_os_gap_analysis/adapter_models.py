"""Immutable outputs produced by the repository evidence adapter."""

from __future__ import annotations

from dataclasses import dataclass, field

from .gate_registry_schema import (
    CurrentDirectEvidenceBinding,
    DomainGateMapping,
    GateDefinition,
    SourceDocumentMapping,
)
from .models import ExecutionState, SourceCategory
from .public_api_compat import bind_public_type


_PUBLIC_MODULE = f"{__package__}.adapters"


@dataclass(frozen=True, slots=True)
class CaseManifest:
    case_id: str
    suite: str
    path: str
    execution_state: ExecutionState = field(default=ExecutionState.NOT_RUN, init=False)
    execution_detail: str = field(
        default="case definition parsed; the case was not executed by this adapter",
        init=False,
    )


@dataclass(frozen=True, slots=True)
class WorkflowArtifactDefinition:
    name: str
    paths: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WorkflowJobDefinition:
    workflow_path: str
    job_id: str
    workflow_category: SourceCategory
    dependency_job_ids: tuple[str, ...]
    artifacts: tuple[WorkflowArtifactDefinition, ...]
    execution_state: ExecutionState = field(default=ExecutionState.NOT_RUN, init=False)
    execution_detail: str = field(
        default="workflow job definition parsed; CI history is not current execution evidence",
        init=False,
    )


@dataclass(frozen=True, slots=True)
class MetadataRecord:
    source_path: str
    metadata_kind: str
    identity: str
    fields: tuple[str, ...]
    execution_state: ExecutionState
    execution_detail: str


@dataclass(frozen=True, slots=True)
class AdapterBundle:
    gate_registry_version: int
    gates: tuple[GateDefinition, ...]
    domain_gate_mappings: tuple[DomainGateMapping, ...]
    source_mappings: tuple[SourceDocumentMapping, ...]
    current_evidence_bindings: tuple[CurrentDirectEvidenceBinding, ...]
    cases: tuple[CaseManifest, ...]
    workflow_jobs: tuple[WorkflowJobDefinition, ...]
    release_metadata: tuple[MetadataRecord, ...]
    artifact_metadata: tuple[MetadataRecord, ...]


for _public_type in (
    CaseManifest,
    WorkflowArtifactDefinition,
    WorkflowJobDefinition,
    MetadataRecord,
    AdapterBundle,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)


__all__ = [
    "AdapterBundle",
    "CaseManifest",
    "MetadataRecord",
    "WorkflowArtifactDefinition",
    "WorkflowJobDefinition",
]
