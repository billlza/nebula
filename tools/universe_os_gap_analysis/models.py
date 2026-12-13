"""Compatibility facade for the canonical Universe OS gap-analysis models.

The model implementations are split by domain responsibility.  This module
retains the historical import, reflection, repr, and pickle surface.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, IntEnum
from typing import Any, Iterable, TypeVar

from .identifiers import ReferenceId, RepositoryPath, StableId, reference
from .model_assessment import (
    AssessmentModel,
    CapabilityAssessment,
    CapabilityDomain,
    GapEntry,
    HardGate,
    ObservedConclusion,
    Recommendation,
    ValidationFinding,
    ValidationResult,
)
from .model_enums import (
    ClosedStrEnum,
    ConfidenceRating,
    EvidenceKind,
    EvidenceStatus,
    ExecutionState,
    FindingSeverity,
    GapCategory,
    LocationKind,
    MaturityScore,
    Ownership,
    RevisionOrigin,
    Severity,
    SourceCategory,
    TargetLevel,
    VerificationState,
)
from .model_evidence import (
    EvidenceConflict,
    EvidenceRecord,
    EvidenceScope,
    SourceInventoryEntry,
    SourceLocation,
    _sorted_locations,
)
from .model_normalization import (
    TEnum,
    _enum_values,
    _normalize_id,
    _references,
    _require_enum,
    _require_text,
    _score,
    _sorted_models,
    _strings,
)
from .model_revision import (
    AssessmentRevision,
    CommittedRevisionAxis,
    CurrentWorktreeAxis,
    ExcludedPath,
    RevisionEvidenceAxes,
    TagBinding,
    TaggedReleaseAxis,
)

# Preserve the historical wildcard imports of this module.
__all__ = [
    "Any", "AssessmentModel", "AssessmentRevision", "CapabilityAssessment",
    "CapabilityDomain", "ClosedStrEnum", "CommittedRevisionAxis", "ConfidenceRating",
    "CurrentWorktreeAxis", "Enum", "EvidenceConflict", "EvidenceKind", "EvidenceRecord",
    "EvidenceScope", "EvidenceStatus", "ExcludedPath", "ExecutionState",
    "FindingSeverity", "GapCategory", "GapEntry", "HardGate", "IntEnum", "Iterable",
    "LocationKind", "MaturityScore", "ObservedConclusion", "Ownership",
    "Recommendation", "ReferenceId", "RepositoryPath", "RevisionEvidenceAxes",
    "RevisionOrigin", "Severity", "SourceCategory", "SourceInventoryEntry",
    "SourceLocation", "StableId", "TEnum", "TagBinding", "TaggedReleaseAxis",
    "TargetLevel", "TypeVar", "ValidationFinding", "ValidationResult",
    "VerificationState", "annotations", "dataclass", "datetime", "field", "reference",
]
