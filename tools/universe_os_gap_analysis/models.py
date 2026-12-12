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
from .model_enums import (
    ClosedStrEnum,
    EvidenceStatus,
    TargetLevel,
    MaturityScore,
    ConfidenceRating,
    GapCategory,
    ExecutionState,
    VerificationState,
    LocationKind,
    RevisionOrigin,
)
from .model_revision import (
    TagBinding,
    TaggedReleaseAxis,
    CommittedRevisionAxis,
    CurrentWorktreeAxis,
    RevisionEvidenceAxes,
)
from .model_enums import EvidenceKind, Ownership, Severity, FindingSeverity, SourceCategory
from .model_revision import ExcludedPath
from .model_evidence import SourceLocation, EvidenceScope
from .model_revision import AssessmentRevision
from .model_evidence import SourceInventoryEntry, EvidenceRecord, EvidenceConflict
from .model_assessment import (
    CapabilityDomain,
    CapabilityAssessment,
    GapEntry,
    HardGate,
    ObservedConclusion,
    Recommendation,
    ValidationFinding,
    ValidationResult,
    AssessmentModel,
)
from .model_normalization import (
    TEnum,
    _normalize_id,
    _require_text,
    _require_enum,
    _score,
    _references,
    _strings,
    _enum_values,
    _sorted_models,
)
from .model_evidence import _sorted_locations
