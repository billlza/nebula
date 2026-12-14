"""Compatibility facade for the canonical Universe OS gap-analysis models.

The model implementations are split by domain responsibility.  This module
retains the historical import, reflection, repr, and pickle surface.
"""

from __future__ import annotations

import typing as _typing
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, IntEnum
from typing import Any, TypeVar

from . import model_evidence as _evidence
from . import model_normalization as _normalization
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
)
from .model_normalization import TEnum
from .model_revision import (
    AssessmentRevision,
    CommittedRevisionAxis,
    CurrentWorktreeAxis,
    ExcludedPath,
    RevisionEvidenceAxes,
    TagBinding,
    TaggedReleaseAxis,
)

# Keep historical module attributes bound to their original providers.
Iterable = _typing.Iterable
_sorted_locations = _evidence._sorted_locations
_enum_values = _normalization._enum_values
_normalize_id = _normalization._normalize_id
_references = _normalization._references
_require_enum = _normalization._require_enum
_require_text = _normalization._require_text
_score = _normalization._score
_sorted_models = _normalization._sorted_models
_strings = _normalization._strings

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
