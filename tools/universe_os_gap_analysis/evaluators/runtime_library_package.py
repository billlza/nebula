"""Compatibility facade for the runtime, library, and package evaluator.

Requirement 8 keeps hosted runtime services distinct from freestanding runtime
facilities, preserves separate future ``core`` / hosted ``std`` / future
``system`` domains, and assesses package-system facets without promoting
preview or hosted evidence.  Public objects retain their established import and
pickle-qualified names while focused sibling modules own immutable types, the
declarative catalog, and fail-closed evidence evaluation.
"""

from __future__ import annotations

import typing as _typing
from dataclasses import dataclass
from enum import Enum

from .. import evidence_policy as _policy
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
from . import runtime_library_package_catalog as _catalog
from . import runtime_library_package_evaluation as _evaluation
from . import runtime_library_package_types as _types
from .runtime_library_package_catalog import RUNTIME_LIBRARY_PACKAGE_CHECKLIST
from .runtime_library_package_evaluation import (
    RuntimeLibraryPackageEvaluator,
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
)

# Older callers also import these helpers directly from the evaluator.
Iterable = _typing.Iterable
Mapping = _typing.Mapping
_record_text = _policy.record_text
_strongest_status = _policy.strongest_status
_FREESTANDING_MARKERS = _catalog._FREESTANDING_MARKERS
_HOSTED_MARKERS = _catalog._HOSTED_MARKERS
_LAYER_ITEMS = _catalog._LAYER_ITEMS
_package_item = _catalog._package_item
_PACKAGE_ITEMS = _catalog._PACKAGE_ITEMS
_PARENT_T1 = _catalog._PARENT_T1
_PARENT_T2 = _catalog._PARENT_T2
_runtime_item = _catalog._runtime_item
_RUNTIME_ITEMS = _catalog._RUNTIME_ITEMS
_STD_ITEM = _catalog._STD_ITEM
_VERIFICATION_MARKERS = _catalog._VERIFICATION_MARKERS
_contains = _evaluation._contains
_CORE_SYSTEM_PREFIXES = _evaluation._CORE_SYSTEM_PREFIXES
_PREVIEW_STATUSES = _evaluation._PREVIEW_STATUSES
_LAYER_CAPABILITY_IDS = _types._LAYER_CAPABILITY_IDS

# Preserve the historical wildcard imports of this module.
__all__ = [
    "RUNTIME_LIBRARY_PACKAGE_CHECKLIST", "CapabilityDomain", "CapabilityKind",
    "ClosedStrEnum", "Enum", "EvidenceBundle", "EvidenceKind", "EvidenceRecord",
    "EvidenceStatus", "GapCategory", "GapEntry", "GuardedEvidence", "Iterable",
    "LibraryLayer", "Mapping", "PackageFacet", "ReferenceId", "RuntimeAspect",
    "RuntimeLibraryChecklistItem", "RuntimeLibraryDomainDraft",
    "RuntimeLibraryEvaluation", "RuntimeLibraryPackageEvaluator", "Severity",
    "StableId", "StdAssessmentDimension", "TargetLevel", "annotations",
    "classify_core_system_import", "dataclass", "evaluate_runtime_library_package",
    "guard_evidence", "is_admitted_implementation", "reference", "stable_id",
]
