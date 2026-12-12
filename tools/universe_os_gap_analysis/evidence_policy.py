"""Shared semantic policy for current implementation evidence.

This module owns the closed vocabularies and pure predicates that decide whether
an evidence record asserts a current implementation.  Capability and target
scope admission remains in :mod:`current_evidence`; keeping the two concerns
separate prevents evaluators from silently drifting to different definitions of
"implemented" while avoiding a dependency on the gate registry here.
"""

from __future__ import annotations

from collections.abc import Iterable

from .models import EvidenceKind, EvidenceRecord, EvidenceStatus, VerificationState


IMPLEMENTED_STATUSES: frozenset[EvidenceStatus] = frozenset(
    {
        EvidenceStatus.COMPILER_TOOLING_GA,
        EvidenceStatus.BACKEND_SDK_GA,
        EvidenceStatus.INSTALLED_PREVIEW,
        EvidenceStatus.REPO_PREVIEW,
        EvidenceStatus.EXPERIMENTAL,
    }
)

DIRECT_IMPLEMENTATION_KINDS: frozenset[EvidenceKind] = frozenset(
    {EvidenceKind.SOURCE, EvidenceKind.TEST_EXECUTION, EvidenceKind.ARTIFACT}
)

REPEATABLE_IMPLEMENTATION_STATUSES: frozenset[EvidenceStatus] = frozenset(
    {
        EvidenceStatus.COMPILER_TOOLING_GA,
        EvidenceStatus.BACKEND_SDK_GA,
        EvidenceStatus.INSTALLED_PREVIEW,
        EvidenceStatus.REPO_PREVIEW,
    }
)

REPEATABLE_EVIDENCE_KINDS: frozenset[EvidenceKind] = frozenset(
    {EvidenceKind.TEST_EXECUTION, EvidenceKind.ARTIFACT}
)

STATUS_STRENGTH_ORDER: tuple[EvidenceStatus, ...] = (
    EvidenceStatus.COMPILER_TOOLING_GA,
    EvidenceStatus.BACKEND_SDK_GA,
    EvidenceStatus.INSTALLED_PREVIEW,
    EvidenceStatus.REPO_PREVIEW,
    EvidenceStatus.EXPERIMENTAL,
    EvidenceStatus.PLANNED,
    EvidenceStatus.UNSUPPORTED,
    EvidenceStatus.UNKNOWN,
)

STATUS_STRENGTH_RANK: dict[EvidenceStatus, int] = {
    status: len(STATUS_STRENGTH_ORDER) - index
    for index, status in enumerate(STATUS_STRENGTH_ORDER)
}


def is_direct_implementation(record: EvidenceRecord) -> bool:
    """Return whether ``record`` asserts a current implementation in any scope."""

    if not isinstance(record, EvidenceRecord):
        raise TypeError("record must be an EvidenceRecord")
    return (
        record.status in IMPLEMENTED_STATUSES
        and record.evidence_kind in DIRECT_IMPLEMENTATION_KINDS
        and record.verification_state is VerificationState.VALIDATED
    )


def is_repeatable_implementation(record: EvidenceRecord) -> bool:
    """Return whether a direct record reaches the repository-repeatable rung."""

    return is_direct_implementation(record) and (
        record.evidence_kind in REPEATABLE_EVIDENCE_KINDS
        or record.status in REPEATABLE_IMPLEMENTATION_STATUSES
    )


def strongest_status(records: Iterable[EvidenceRecord]) -> EvidenceStatus:
    """Return the strongest status literally present, without promotion."""

    return strongest_evidence_status(record.status for record in records)


def strongest_evidence_status(
    statuses: Iterable[EvidenceStatus],
) -> EvidenceStatus:
    """Return the strongest literal value from an evidence-status iterable."""

    present = set(statuses)
    if not all(isinstance(status, EvidenceStatus) for status in present):
        raise TypeError("statuses must contain EvidenceStatus values")
    for status in STATUS_STRENGTH_ORDER:
        if status in present:
            return status
    return EvidenceStatus.UNKNOWN


def record_text(record: EvidenceRecord) -> str:
    """Return the normalized text evaluators use for marker matching."""

    if not isinstance(record, EvidenceRecord):
        raise TypeError("record must be an EvidenceRecord")
    return f"{record.claim_key}\n{record.claim}".lower()


__all__ = [
    "DIRECT_IMPLEMENTATION_KINDS",
    "IMPLEMENTED_STATUSES",
    "REPEATABLE_EVIDENCE_KINDS",
    "REPEATABLE_IMPLEMENTATION_STATUSES",
    "STATUS_STRENGTH_ORDER",
    "STATUS_STRENGTH_RANK",
    "is_direct_implementation",
    "is_repeatable_implementation",
    "record_text",
    "strongest_evidence_status",
    "strongest_status",
]
