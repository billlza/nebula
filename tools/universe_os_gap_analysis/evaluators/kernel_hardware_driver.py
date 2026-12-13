"""Kernel, hardware/firmware, and driver evaluator compatibility facade.

The evaluator covers Requirements 10.1-10.3, 10.6, and 12.6. Each listed
hardware, kernel, and driver subsystem remains an independent capability domain
and gap. No direct, admitted implementation evidence still means maturity score
zero; boundary documents, boot prerequisites, and QEMU serial output do not lift
an adjacent subsystem.

The implementation is split by responsibility: public value types, three
declarative subsystem catalogs, catalog composition, and evaluation policy. This
module preserves the original import and serialization surface.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Mapping

from ..claim_guard import GuardedEvidence, guard_evidence
from ..current_evidence import is_admitted_implementation
from ..evidence import EvidenceBundle
from ..evidence_policy import record_text as _record_text
from ..evidence_policy import strongest_status as _strongest_status
from ..identifiers import ReferenceId, StableId, reference, stable_id
from ..models import (
    CapabilityDomain,
    EvidenceKind,
    EvidenceRecord,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    MaturityScore,
    Severity,
    TargetLevel,
)
from .driver_hardware_catalog import _DRIVER_ITEMS
from .kernel_hardware_catalog import _HARDWARE_ITEMS
from .kernel_hardware_driver_catalog import KERNEL_HARDWARE_DRIVER_CHECKLIST
from .kernel_hardware_driver_evaluation import (
    _PARENT_T3,
    KernelHardwareDriverEvaluator,
    _contains,
    evaluate_kernel_hardware_driver,
)
from .kernel_hardware_driver_types import (
    _DOC_KERNEL_BOUNDARY,
    _DOC_READINESS,
    ASPECT_DRIVER,
    ASPECT_HARDWARE,
    ASPECT_KERNEL,
    CapabilityAspect,
    KernelHardwareDriverEvaluation,
    SubsystemChecklistItem,
    SubsystemDomainDraft,
)
from .kernel_subsystem_catalog import _KERNEL_ITEMS

# Preserve the historical wildcard imports of this module.
__all__ = [
    "ASPECT_DRIVER", "ASPECT_HARDWARE", "ASPECT_KERNEL",
    "KERNEL_HARDWARE_DRIVER_CHECKLIST", "CapabilityAspect", "CapabilityDomain", "Enum",
    "EvidenceBundle", "EvidenceKind", "EvidenceRecord", "EvidenceStatus", "GapCategory",
    "GapEntry", "GuardedEvidence", "Iterable", "KernelHardwareDriverEvaluation",
    "KernelHardwareDriverEvaluator", "Mapping", "MaturityScore", "ReferenceId",
    "Severity", "StableId", "SubsystemChecklistItem", "SubsystemDomainDraft",
    "TargetLevel", "annotations", "dataclass", "evaluate_kernel_hardware_driver",
    "guard_evidence", "is_admitted_implementation", "reference", "stable_id",
]
