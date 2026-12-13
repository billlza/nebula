"""Boot evaluator and pre-kernel Hard-Gate candidate generation.

The evaluator keeps object emission, deterministic linking, boot-media
assembly, and QEMU execution as distinct fail-closed stages.  A primitive
``ET_REL`` proof is only an input to the linked-ELF join and a serial hello is
not evidence of a kernel or operating system.

Implementation is split by responsibility: immutable public value types,
declarative chain data, evidence assessment/model construction, and structural
validation.  This module remains the compatibility facade for every historical
public import and pickle-qualified type name.
"""

from __future__ import annotations

# These imports intentionally retain the facade's historical public attributes.
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Mapping

from ..catalog import SHORTEST_EVIDENCE_PATH_TEMPLATE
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
    HardGate,
    MaturityScore,
    Severity,
    TargetLevel,
)
from .boot_evaluation import (
    BootEvaluation,
    BootEvaluator,
    _contains,
    evaluate_boot,
)
from .boot_specs import (
    _PARENT_T2,
    _PARENT_T3,
    BOOT_CHAIN_SPECS,
    BRANCH_BACKEND_BOOTSTRAP,
    BRANCH_BOOT_TOOLCHAIN,
    JOIN_GATE_KEY,
)
from .boot_types import BootGateSpec, BootStageAssessment, BootStageKind
from .boot_validation import (
    _validate_boot_contracts,
    _validate_chain_against_template,
    _validate_specs,
)

# Preserve the historical wildcard imports of this module.
__all__ = [
    "BOOT_CHAIN_SPECS", "BRANCH_BACKEND_BOOTSTRAP", "BRANCH_BOOT_TOOLCHAIN",
    "JOIN_GATE_KEY", "SHORTEST_EVIDENCE_PATH_TEMPLATE", "BootEvaluation",
    "BootEvaluator", "BootGateSpec", "BootStageAssessment", "BootStageKind",
    "CapabilityDomain", "Enum", "EvidenceBundle", "EvidenceKind", "EvidenceRecord",
    "EvidenceStatus", "GapCategory", "GapEntry", "GuardedEvidence", "HardGate",
    "Iterable", "Mapping", "MaturityScore", "ReferenceId", "Severity", "StableId",
    "TargetLevel", "annotations", "dataclass", "evaluate_boot", "guard_evidence",
    "is_admitted_implementation", "reference", "stable_id",
]


_validate_boot_contracts()
