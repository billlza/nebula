"""Deterministic evidence matching and exact-scope admission rules."""

from __future__ import annotations

from typing import Iterable, Mapping

from ..current_evidence import is_admitted_implementation
from ..evidence_policy import record_text
from ..models import EvidenceKind, EvidenceRecord, TargetLevel
from .memory_concurrency_specs import (
    OWNERSHIP_CAPABILITY_ID,
    SCHEDULER_INDEPENDENT_CAPABILITY_ID,
    _EXCLUSION_MARKERS,
    _HOSTED_COOPERATIVE_MARKERS,
    _NORMATIVE_MODEL_MARKERS,
    _OWNERSHIP_ASSISTANCE_MARKERS,
    _SCHEDULER_INDEPENDENT_MARKERS,
)
from .memory_concurrency_types import (
    CapabilityKind,
    ConcurrencyModelStrength,
    MemorySafetyChecklistItem,
    SafetyModelStrength,
)


def contains(text: str, markers: Iterable[str]) -> bool:
    """Return whether text contains at least one closed-vocabulary marker."""

    return any(marker in text for marker in markers)


def matching_records(
    records: tuple[EvidenceRecord, ...], item: MemorySafetyChecklistItem
) -> tuple[EvidenceRecord, ...]:
    """Select records whose normalized claim text matches one checklist item."""

    return tuple(
        record for record in records if contains(record_text(record), item.markers)
    )


def current_or_specified(
    record: EvidenceRecord,
    present_permitted: Mapping[str, bool],
    capability_id: str,
    target_level: TargetLevel,
) -> bool:
    """Admit a normative specification or an exact, validated implementation."""

    if record.evidence_kind is EvidenceKind.SPECIFICATION:
        return True
    return is_admitted_implementation(
        record, capability_id, target_level
    ) and present_permitted.get(str(record.id), False)


def safety_model_strength(
    records: tuple[EvidenceRecord, ...],
    present_permitted: Mapping[str, bool],
) -> SafetyModelStrength:
    """Distinguish a normative model from Rep x Owner / borrow assistance."""

    has_normative = False
    has_assistance = False
    for record in records:
        text = record_text(record)
        ownership_related = contains(
            text, ("ownership", "borrow", "move", "lifetime", "alias", "rep")
        )
        if not ownership_related:
            continue
        if contains(text, _OWNERSHIP_ASSISTANCE_MARKERS):
            has_assistance = True
        if contains(text, _NORMATIVE_MODEL_MARKERS) and current_or_specified(
            record,
            present_permitted,
            str(OWNERSHIP_CAPABILITY_ID),
            TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        ):
            has_normative = True
    if has_normative:
        return SafetyModelStrength.NORMATIVE
    if has_assistance:
        return SafetyModelStrength.ASSISTANCE_ONLY
    return SafetyModelStrength.ABSENT


def concurrency_model_strength(
    records: tuple[EvidenceRecord, ...],
    present_permitted: Mapping[str, bool],
) -> ConcurrencyModelStrength:
    """Detect hosted cooperative async vs scheduler-independent implementation."""

    has_scheduler_independent = False
    has_hosted_cooperative = False
    for record in records:
        text = record_text(record)
        if (
            contains(text, _SCHEDULER_INDEPENDENT_MARKERS)
            and is_admitted_implementation(
                record,
                str(SCHEDULER_INDEPENDENT_CAPABILITY_ID),
                TargetLevel.T2_FREESTANDING_SUBSTRATE,
            )
            and present_permitted.get(str(record.id), False)
        ):
            has_scheduler_independent = True
        if contains(text, _HOSTED_COOPERATIVE_MARKERS):
            has_hosted_cooperative = True
    if has_scheduler_independent:
        return ConcurrencyModelStrength.SCHEDULER_INDEPENDENT
    if has_hosted_cooperative:
        return ConcurrencyModelStrength.HOSTED_COOPERATIVE_ONLY
    return ConcurrencyModelStrength.ABSENT


def is_satisfied(
    item: MemorySafetyChecklistItem,
    matched: tuple[EvidenceRecord, ...],
    present_permitted: Mapping[str, bool],
    safety_strength: SafetyModelStrength,
    concurrency_strength: ConcurrencyModelStrength,
) -> tuple[bool, SafetyModelStrength | None, ConcurrencyModelStrength | None]:
    """Apply the checklist kind's unchanged fail-closed satisfaction rule."""

    if item.kind is CapabilityKind.SCHEDULER_INDEPENDENT:
        satisfied = any(
            contains(record_text(record), _SCHEDULER_INDEPENDENT_MARKERS)
            and is_admitted_implementation(
                record, str(item.capability_id), item.target_level
            )
            and present_permitted.get(str(record.id), False)
            for record in matched
        )
        return satisfied, None, concurrency_strength
    if item.kind is CapabilityKind.NORMATIVE_MODEL:
        if item.capability_id == OWNERSHIP_CAPABILITY_ID:
            satisfied = any(
                contains(record_text(record), _NORMATIVE_MODEL_MARKERS)
                and current_or_specified(
                    record,
                    present_permitted,
                    str(item.capability_id),
                    item.target_level,
                )
                for record in matched
            )
            return satisfied, safety_strength, None
        satisfied = any(
            contains(record_text(record), _NORMATIVE_MODEL_MARKERS)
            and current_or_specified(
                record,
                present_permitted,
                str(item.capability_id),
                item.target_level,
            )
            for record in matched
        )
        return satisfied, None, None
    satisfied = any(
        contains(record_text(record), _NORMATIVE_MODEL_MARKERS)
        and is_admitted_implementation(
            record, str(item.capability_id), item.target_level
        )
        and present_permitted.get(str(record.id), False)
        for record in matched
    )
    return satisfied, None, None


def exclusion_limitations(
    matched: tuple[EvidenceRecord, ...],
) -> tuple[str, ...]:
    """Collect disclosed opaque/dynamic/FFI/unsafe exclusions verbatim."""

    limitations: set[str] = set()
    for record in matched:
        disclosed = "\n".join((*record.limitations, *record.trust_assumptions)).lower()
        for markers in _EXCLUSION_MARKERS.values():
            if contains(disclosed, markers):
                for limitation in record.limitations:
                    if contains(limitation.lower(), markers):
                        limitations.add(limitation)
    return tuple(sorted(limitations))


__all__ = [
    "concurrency_model_strength",
    "contains",
    "current_or_specified",
    "exclusion_limitations",
    "is_satisfied",
    "matching_records",
    "safety_model_strength",
]
