"""Stable public facade for evidence collection and evidence policy models.

Candidate construction, current-evidence admission, normalization, and conflict
detection have distinct owners. This module preserves the original public
imports and keeps :class:`EvidenceCollector` at its established import path.
"""

from __future__ import annotations

import typing as _typing

# Keep the original dataclasses imports visible to static type checkers.
from dataclasses import dataclass, field

from . import adapters as _adapters
from . import identifiers as _identifiers
from . import models as _models
from .adapters import AdapterBundle
from .evidence_core import (
    ClaimInput,
    EvidenceBundle,
    EvidenceConflictDetector,
    decide_status,
    detect_evidence_conflicts,
)
from .evidence_inputs import build_claim_inputs
from .evidence_normalization import normalize_evidence
from .execution import ExecutionEvidence
from .identifiers import ReferenceId, reference, stable_id
from .models import AssessmentRevision, SourceInventoryEntry

# Direct imports retain these names outside the curated __all__ list.
Iterable = _typing.Iterable
Mapping = _typing.Mapping
CaseManifest = _adapters.CaseManifest
GateDefinition = _adapters.GateDefinition
MetadataRecord = _adapters.MetadataRecord
SourceDocumentMapping = _adapters.SourceDocumentMapping
WorkflowJobDefinition = _adapters.WorkflowJobDefinition
RepositoryPath = _identifiers.RepositoryPath
StableId = _identifiers.StableId
ConfidenceRating = _models.ConfidenceRating
EvidenceConflict = _models.EvidenceConflict
EvidenceKind = _models.EvidenceKind
EvidenceRecord = _models.EvidenceRecord
EvidenceScope = _models.EvidenceScope
EvidenceStatus = _models.EvidenceStatus
ExecutionState = _models.ExecutionState
LocationKind = _models.LocationKind
RevisionOrigin = _models.RevisionOrigin
SourceCategory = _models.SourceCategory
SourceLocation = _models.SourceLocation
TargetLevel = _models.TargetLevel
VerificationState = _models.VerificationState


class EvidenceCollector:
    """Turn inventory, adapter, and execution inputs into canonical evidence."""

    def collect(
        self,
        revision: AssessmentRevision,
        inventory: Iterable[SourceInventoryEntry],
        bundle: AdapterBundle,
        execution_evidence: Iterable[ExecutionEvidence] = (),
    ) -> EvidenceBundle:
        if not isinstance(revision, AssessmentRevision):
            raise TypeError("revision must be an AssessmentRevision")
        if not isinstance(bundle, AdapterBundle):
            raise TypeError("bundle must be an AdapterBundle")
        entries = tuple(inventory)
        if not all(isinstance(item, SourceInventoryEntry) for item in entries):
            raise TypeError("inventory must contain SourceInventoryEntry values")
        executions = tuple(execution_evidence)
        if not all(isinstance(item, ExecutionEvidence) for item in executions):
            raise TypeError(
                "execution_evidence must contain ExecutionEvidence values"
            )

        revision_ref = reference(
            stable_id("revision", revision.commit_id, revision.worktree_fingerprint)
        )
        inputs = build_claim_inputs(revision, entries, bundle, executions)
        return normalize_evidence(inputs, revision_ref)

    @staticmethod
    def _normalize(
        inputs: list[ClaimInput], revision_ref: ReferenceId
    ) -> EvidenceBundle:
        """Retain the tested collector seam while delegating its implementation."""

        return normalize_evidence(inputs, revision_ref)


def collect_evidence(
    revision: AssessmentRevision,
    inventory: Iterable[SourceInventoryEntry],
    bundle: AdapterBundle,
    execution_evidence: Iterable[ExecutionEvidence] = (),
) -> EvidenceBundle:
    """Convenience API for the Evidence Collector, normalizer, and deduplicator."""

    return EvidenceCollector().collect(revision, inventory, bundle, execution_evidence)


__all__ = [
    "ClaimInput",
    "EvidenceBundle",
    "EvidenceCollector",
    "EvidenceConflictDetector",
    "collect_evidence",
    "decide_status",
    "detect_evidence_conflicts",
]
