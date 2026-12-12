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
from ..evidence_policy import (
    record_text as _record_text,
    strongest_status as _strongest_status,
)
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
    KernelHardwareDriverEvaluator,
    _contains,
    _PARENT_T3,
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
    _DOC_KERNEL_BOUNDARY,
    _DOC_READINESS,
)
from .kernel_subsystem_catalog import _KERNEL_ITEMS
