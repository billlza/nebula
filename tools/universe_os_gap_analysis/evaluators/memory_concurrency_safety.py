"""Memory, ownership, concurrency, and low-level safety evaluator facade.

The implementation remains fail closed: ownership assistance is distinct from
a normative model, hosted cooperative async cannot satisfy scheduler-independent
concurrency, and implementation evidence must remain validated, exactly scoped,
and permitted by Claim Guard. Focused sibling modules own immutable values,
closed specifications, the capability catalog, matching, and evaluation while
this module preserves the established import and pickle surface.
"""

from __future__ import annotations

import typing as _typing
from dataclasses import dataclass
from enum import Enum

from .. import evidence_policy as _policy
from ..catalog import CapabilityBoundary
from ..claim_guard import GuardedEvidence, guard_evidence
from ..current_evidence import is_admitted_implementation
from ..evidence import EvidenceBundle
from ..identifiers import ReferenceId, StableId, reference, stable_id
from ..models import (
    CapabilityDomain,
    ClosedStrEnum,
    EvidenceKind,
    EvidenceRecord,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    Severity,
    TargetLevel,
)
from . import memory_concurrency_matching as _matching
from . import memory_concurrency_specs as _specs
from .memory_concurrency_catalog import MEMORY_SAFETY_CHECKLIST
from .memory_concurrency_evaluation import (
    MemoryConcurrencySafetyEvaluator,
    evaluate_memory_concurrency_safety,
)
from .memory_concurrency_types import (
    CapabilityKind,
    ConcurrencyModelStrength,
    MemorySafetyChecklistItem,
    MemorySafetyDomainDraft,
    MemorySafetyEvaluation,
    SafetyModelStrength,
)

# Older callers also import these helpers directly from the evaluator.
Iterable = _typing.Iterable
Mapping = _typing.Mapping
_IMPLEMENTED_STATUSES = _policy.IMPLEMENTED_STATUSES
_record_text = _policy.record_text
_strongest_status = _policy.strongest_status
_contains = _matching.contains
_EXCLUSION_MARKERS = _specs._EXCLUSION_MARKERS
_HOSTED_COOPERATIVE_MARKERS = _specs._HOSTED_COOPERATIVE_MARKERS
_NORMATIVE_MODEL_MARKERS = _specs._NORMATIVE_MODEL_MARKERS
_OWNERSHIP_ASSISTANCE_MARKERS = _specs._OWNERSHIP_ASSISTANCE_MARKERS
_PARENT_T1 = _specs._PARENT_T1
_PARENT_T2 = _specs._PARENT_T2
_SCHEDULER_INDEPENDENT_MARKERS = _specs._SCHEDULER_INDEPENDENT_MARKERS


__all__ = [
    "CapabilityBoundary",
    "CapabilityDomain",
    "CapabilityKind",
    "ClosedStrEnum",
    "ConcurrencyModelStrength",
    "Enum",
    "EvidenceBundle",
    "EvidenceKind",
    "EvidenceRecord",
    "EvidenceStatus",
    "GapCategory",
    "GapEntry",
    "GuardedEvidence",
    "Iterable",
    "MEMORY_SAFETY_CHECKLIST",
    "Mapping",
    "MemoryConcurrencySafetyEvaluator",
    "MemorySafetyChecklistItem",
    "MemorySafetyDomainDraft",
    "MemorySafetyEvaluation",
    "ReferenceId",
    "SafetyModelStrength",
    "Severity",
    "StableId",
    "TargetLevel",
    "dataclass",
    "evaluate_memory_concurrency_safety",
    "guard_evidence",
    "is_admitted_implementation",
    "reference",
    "stable_id",
]
