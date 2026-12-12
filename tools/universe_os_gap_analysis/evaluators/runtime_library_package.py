"""Compatibility facade for the runtime, library, and package evaluator.

Requirement 8 keeps hosted runtime services distinct from freestanding runtime
facilities, preserves separate future ``core`` / hosted ``std`` / future
``system`` domains, and assesses package-system facets without promoting
preview or hosted evidence.  Public objects retain their established import and
pickle-qualified names while focused sibling modules own immutable types, the
declarative catalog, and fail-closed evidence evaluation.
"""

from __future__ import annotations

# Historical compatibility imports intentionally remain module attributes.
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Mapping

from ..claim_guard import GuardedEvidence, guard_evidence
from ..current_evidence import is_admitted_implementation
from ..evidence import EvidenceBundle
from ..evidence_policy import (
    record_text as _record_text,
    strongest_status as _strongest_status,
)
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
from .runtime_library_package_catalog import (
    RUNTIME_LIBRARY_PACKAGE_CHECKLIST,
    _FREESTANDING_MARKERS,
    _HOSTED_MARKERS,
    _LAYER_ITEMS,
    _PACKAGE_ITEMS,
    _PARENT_T1,
    _PARENT_T2,
    _RUNTIME_ITEMS,
    _STD_ITEM,
    _VERIFICATION_MARKERS,
    _package_item,
    _runtime_item,
)
from .runtime_library_package_evaluation import (
    RuntimeLibraryPackageEvaluator,
    _CORE_SYSTEM_PREFIXES,
    _PREVIEW_STATUSES,
    _contains,
    classify_core_system_import,
    evaluate_runtime_library_package,
)
from .runtime_library_package_types import (
    CapabilityKind,
    LibraryLayer,
    PackageFacet,
    RuntimeAspect,
    RuntimeLibraryChecklistItem,
    RuntimeLibraryDomainDraft,
    RuntimeLibraryEvaluation,
    StdAssessmentDimension,
    _LAYER_CAPABILITY_IDS,
)
