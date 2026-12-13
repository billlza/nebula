"""Userspace, system-service, and product-shell evaluator facade.

This evaluator preserves the independent isolation, userspace service/IPC,
update-recovery, and shell gate groups for the staged T4 isolated-userspace
layer. Host-owned adjacency remains T0 evidence and cannot satisfy a T4 claim;
only direct, validated, exact-scope evidence admitted by the Claim Guard can
raise a capability above maturity score zero.

The implementation is split by responsibility into public value types, a
declarative capability catalog, and evaluation policy. This facade retains the
established import, type-identity, and serialization surface.
"""

from __future__ import annotations

# These imports intentionally preserve the module's established public names.
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Mapping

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
    MaturityScore,
    Ownership,
    Severity,
    TargetLevel,
)
from .userspace_services_shell_catalog import USERSPACE_CHECKLIST
from .userspace_services_shell_evaluation import (
    UserspaceServicesShellEvaluator,
    evaluate_userspace_services_shell,
)
from .userspace_services_shell_types import (
    CapabilityKind,
    ProcessBoundaryStrength,
    UserspaceChecklistItem,
    UserspaceDomainDraft,
    UserspaceEvaluation,
    UserspaceGateGroup,
    gate_id,
)

# Preserve the historical wildcard imports of this module.
__all__ = [
    "USERSPACE_CHECKLIST", "CapabilityDomain", "CapabilityKind", "ClosedStrEnum",
    "Enum", "EvidenceBundle", "EvidenceKind", "EvidenceRecord", "EvidenceStatus",
    "GapCategory", "GapEntry", "GuardedEvidence", "Iterable", "Mapping",
    "MaturityScore", "Ownership", "ProcessBoundaryStrength", "ReferenceId", "Severity",
    "StableId", "TargetLevel", "UserspaceChecklistItem", "UserspaceDomainDraft",
    "UserspaceEvaluation", "UserspaceGateGroup", "UserspaceServicesShellEvaluator",
    "annotations", "dataclass", "evaluate_userspace_services_shell", "gate_id",
    "guard_evidence", "is_admitted_implementation", "reference", "stable_id",
]
