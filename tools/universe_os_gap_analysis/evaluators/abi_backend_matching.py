"""Evidence matching and admission rules for ABI/backend evaluation."""

from __future__ import annotations

from typing import Iterable, Mapping

from ..current_evidence import is_admitted_implementation, record_applies_to_capability
from ..evidence_policy import record_text
from ..models import EvidenceKind, EvidenceRecord, TargetLevel, VerificationState
from .abi_backend_results import PrimitiveObjectFinding, T1IndependenceAssessment
from .abi_backend_specs import (
    ACCEPTED_BOOTSTRAP_MARKERS,
    EXTERNAL_CLANG_MARKERS,
    GENERATED_CPP_MARKERS,
    INVENTORY_COMPLETE_MARKERS,
    LOW_LEVEL_PRIMITIVES,
    PIPELINE_BOOTSTRAP,
    PRIMITIVE_OBJECT_MARKERS,
)
from .abi_backend_types import AbiBackendCapabilityKind, AbiBackendChecklistItem


def contains_marker(text: str, markers: Iterable[str]) -> bool:
    """Return whether lower-cased evidence text contains a closed marker."""

    return any(marker in text for marker in markers)


def matching_records(
    records: tuple[EvidenceRecord, ...], item: AbiBackendChecklistItem
) -> tuple[EvidenceRecord, ...]:
    """Select records whose claim text matches one checklist item's vocabulary."""

    return tuple(
        record for record in records if contains_marker(record_text(record), item.markers)
    )


def _is_clang_or_primitive_backed(record: EvidenceRecord) -> bool:
    text = record_text(record)
    return contains_marker(text, PRIMITIVE_OBJECT_MARKERS) or contains_marker(
        text, GENERATED_CPP_MARKERS + EXTERNAL_CLANG_MARKERS
    )


def record_satisfies(
    item: AbiBackendChecklistItem,
    record: EvidenceRecord,
    present_permitted: Mapping[str, bool],
) -> bool:
    """Apply the checklist kind's exact evidence-admission rule."""

    is_spec = record.evidence_kind is EvidenceKind.SPECIFICATION
    current = (
        is_admitted_implementation(record, str(item.capability_id), item.target_level)
        and present_permitted.get(str(record.id), False)
    )
    if item.kind is AbiBackendCapabilityKind.ABI_HOSTED:
        return is_spec or current
    if item.kind is AbiBackendCapabilityKind.ABI_FREESTANDING:
        return current
    if item.kind is AbiBackendCapabilityKind.PIPELINE_IMPLEMENTED:
        return is_spec or current
    return current and not _is_clang_or_primitive_backed(record)


def assess_t1_independence(
    records: tuple[EvidenceRecord, ...], present_permitted: Mapping[str, bool]
) -> T1IndependenceAssessment:
    """Assess the production-dependency blockers from Requirements 7.4 and 7.5."""

    generated_cpp = any(
        contains_marker(record_text(record), GENERATED_CPP_MARKERS) for record in records
    )
    external_clang = any(
        contains_marker(record_text(record), EXTERNAL_CLANG_MARKERS) for record in records
    )
    inventory_complete = any(
        contains_marker(record_text(record), INVENTORY_COMPLETE_MARKERS)
        and is_admitted_implementation(
            record,
            str(PIPELINE_BOOTSTRAP),
            TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        )
        and present_permitted.get(str(record.id), False)
        for record in records
    )
    accepted_bootstrap = any(
        contains_marker(record_text(record), ACCEPTED_BOOTSTRAP_MARKERS)
        and is_admitted_implementation(
            record,
            str(PIPELINE_BOOTSTRAP),
            TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        )
        and present_permitted.get(str(record.id), False)
        for record in records
    )

    reasons: list[str] = []
    if not inventory_complete:
        reasons.append(
            "The production compiler dependency inventory is incomplete, so "
            "T1_Independent_Language_Platform is unachieved (Requirement 7.4)."
        )
    if (generated_cpp or external_clang) and not accepted_bootstrap:
        reasons.append(
            "Generated C++ or external clang remains a production dependency "
            "without an accepted independent bootstrap path, so "
            "T1_Independent_Language_Platform is unachieved (Requirement 7.5)."
        )

    return T1IndependenceAssessment(
        generated_cpp_dependency=generated_cpp,
        external_clang_dependency=external_clang,
        dependency_inventory_complete=inventory_complete,
        accepted_independent_bootstrap=accepted_bootstrap,
        achieved=not reasons,
        blocking_reasons=tuple(reasons),
    )


def assess_primitive_object(
    records: tuple[EvidenceRecord, ...],
) -> PrimitiveObjectFinding:
    """Apply the exact scoped and validated primitive-object proof boundary."""

    gate_passed = any(
        contains_marker(record_text(record), PRIMITIVE_OBJECT_MARKERS)
        and record.evidence_kind in {EvidenceKind.TEST_EXECUTION, EvidenceKind.ARTIFACT}
        and record.verification_state is VerificationState.VALIDATED
        and record_applies_to_capability(
            record,
            str(LOW_LEVEL_PRIMITIVES),
            TargetLevel.T2_FREESTANDING_SUBSTRATE,
        )
        for record in records
    )
    return PrimitiveObjectFinding(gate_passed=gate_passed)


__all__ = [
    "assess_primitive_object",
    "assess_t1_independence",
    "contains_marker",
    "matching_records",
    "record_satisfies",
]
