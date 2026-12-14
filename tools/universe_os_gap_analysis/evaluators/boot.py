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

import typing as _typing
from dataclasses import dataclass
from enum import Enum

from .. import evidence_policy as _policy
from ..catalog import SHORTEST_EVIDENCE_PATH_TEMPLATE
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
    HardGate,
    MaturityScore,
    Severity,
    TargetLevel,
)
from . import boot_evaluation as _evaluation
from . import boot_specs as _specs
from . import boot_validation as _validation
from .boot_evaluation import BootEvaluation, BootEvaluator, evaluate_boot
from .boot_specs import (
    BOOT_CHAIN_SPECS,
    BRANCH_BACKEND_BOOTSTRAP,
    BRANCH_BOOT_TOOLCHAIN,
    JOIN_GATE_KEY,
)
from .boot_types import BootGateSpec, BootStageAssessment, BootStageKind
from .boot_validation import _validate_boot_contracts

# Older callers also import these helpers directly from the evaluator.
Iterable = _typing.Iterable
Mapping = _typing.Mapping
_contains = _evaluation._contains
_PARENT_T2 = _specs._PARENT_T2
_PARENT_T3 = _specs._PARENT_T3
_validate_chain_against_template = _validation._validate_chain_against_template
_validate_specs = _validation._validate_specs
_record_text = _policy.record_text
_strongest_status = _policy.strongest_status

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
