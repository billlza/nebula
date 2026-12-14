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
    EvidenceKind,
    EvidenceRecord,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    MaturityScore,
    Severity,
    TargetLevel,
)
from . import driver_hardware_catalog as _drivers
from . import kernel_hardware_catalog as _hardware
from . import kernel_hardware_driver_evaluation as _evaluation
from . import kernel_hardware_driver_types as _types
from . import kernel_subsystem_catalog as _subsystems
from .kernel_hardware_driver_catalog import KERNEL_HARDWARE_DRIVER_CHECKLIST
from .kernel_hardware_driver_evaluation import (
    KernelHardwareDriverEvaluator,
    evaluate_kernel_hardware_driver,
)
from .kernel_hardware_driver_types import (
    ASPECT_DRIVER,
    ASPECT_HARDWARE,
    ASPECT_KERNEL,
    CapabilityAspect,
    KernelHardwareDriverEvaluation,
    SubsystemChecklistItem,
    SubsystemDomainDraft,
)

# Older callers also import these helpers directly from the evaluator.
Iterable = _typing.Iterable
Mapping = _typing.Mapping
_DRIVER_ITEMS = _drivers._DRIVER_ITEMS
_record_text = _policy.record_text
_strongest_status = _policy.strongest_status
_HARDWARE_ITEMS = _hardware._HARDWARE_ITEMS
_contains = _evaluation._contains
_PARENT_T3 = _evaluation._PARENT_T3
_DOC_KERNEL_BOUNDARY = _types._DOC_KERNEL_BOUNDARY
_DOC_READINESS = _types._DOC_READINESS
_KERNEL_ITEMS = _subsystems._KERNEL_ITEMS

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
