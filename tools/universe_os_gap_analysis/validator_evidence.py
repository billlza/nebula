"""Evidence-support invariants used by the canonical model validator.

This module owns only the semantic checks that decide whether non-zero domain
assessments and Hard Gates have qualifying direct evidence. Cross-reference,
report-shape, graph, and publication checks remain in :mod:`validator`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from .current_evidence import is_admitted_implementation
from .evidence_policy import IMPLEMENTED_STATUSES, is_direct_implementation
from .models import (
    CapabilityAssessment,
    CapabilityDomain,
    EvidenceRecord,
    HardGate,
)


EVD_INVALID_ASSESSMENT_SUPPORT = "EVD-INVALID-ASSESSMENT-SUPPORT"
EVD_INVALID_GATE_SUPPORT = "EVD-INVALID-GATE-SUPPORT"

FindingReporter = Callable[[str, Iterable[str], Iterable[object]], None]


def scope_matches_domains(
    record: EvidenceRecord,
    domain_by_id: dict[str, CapabilityDomain],
) -> bool:
    """Require every scoped capability to resolve at exactly its target level."""

    capability_ids = {str(ref) for ref in record.scope.capability_ids}
    domains = tuple(domain_by_id.get(ref) for ref in capability_ids)
    return bool(domains) and all(domain is not None for domain in domains) and set(
        record.scope.target_levels
    ) == {domain.target_level for domain in domains if domain is not None}


def check_assessment_evidence(
    assessment: CapabilityAssessment,
    *,
    report_error: FindingReporter,
    evidence_by_id: dict[str, EvidenceRecord],
    domain_by_id: dict[str, CapabilityDomain],
) -> None:
    """Reject every non-zero assessment lacking exact admitted support."""

    if max(int(assessment.raw_score), int(assessment.effective_score)) == 0:
        return
    domain_id = str(assessment.domain_id)
    domain = domain_by_id.get(domain_id)
    invalid = tuple(
        str(ref)
        for ref in assessment.evidence_ids
        if (record := evidence_by_id.get(str(ref))) is None
        or domain is None
        or not is_admitted_implementation(record, domain_id, domain.target_level)
        or not scope_matches_domains(record, domain_by_id)
    )
    if (
        assessment.evidence_status not in IMPLEMENTED_STATUSES
        or not assessment.evidence_ids
        or invalid
    ):
        report_error(
            EVD_INVALID_ASSESSMENT_SUPPORT,
            ("3.6", "9.7", "10.6"),
            (domain_id, *invalid),
        )


def check_hard_gate_evidence(
    model_gates: Iterable[HardGate],
    *,
    report_error: FindingReporter,
    evidence_by_id: dict[str, EvidenceRecord],
    domain_by_id: dict[str, CapabilityDomain],
    unknown_reference_code: str,
) -> None:
    """Require at least one qualifying exact support for every non-zero gate."""

    for gate in model_gates:
        if int(gate.maturity_score) == 0:
            continue
        missing = tuple(
            str(ref) for ref in gate.evidence_ids if str(ref) not in evidence_by_id
        )
        if missing:
            report_error(
                unknown_reference_code,
                ("3.3", "9.7"),
                (str(gate.id), *missing),
            )
        supported = any(
            is_direct_implementation(record)
            and scope_matches_domains(record, domain_by_id)
            and set(record.scope.target_levels) == {gate.target_level}
            for ref in gate.evidence_ids
            if (record := evidence_by_id.get(str(ref))) is not None
        )
        if gate.status not in IMPLEMENTED_STATUSES or not supported:
            report_error(
                EVD_INVALID_GATE_SUPPORT,
                ("3.3", "3.6", "9.7"),
                (str(gate.id),),
            )


__all__ = [
    "EVD_INVALID_ASSESSMENT_SUPPORT",
    "EVD_INVALID_GATE_SUPPORT",
    "check_assessment_evidence",
    "check_hard_gate_evidence",
    "scope_matches_domains",
]
