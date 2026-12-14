"""Construct evidence groups for evaluator and property tests in input order."""

from __future__ import annotations

from collections.abc import Iterable

from tools.universe_os_gap_analysis.evidence import EvidenceBundle
from tools.universe_os_gap_analysis.models import EvidenceRecord, EvidenceScope

EMPTY_SCOPE = EvidenceScope()


def bundle_from_records(records: Iterable[EvidenceRecord]) -> EvidenceBundle:
    ordered = tuple(records)
    groups: dict[str, tuple[EvidenceRecord, ...]] = {}
    shared: dict[str, list[EvidenceRecord]] = {}
    for record in ordered:
        key = record.claim_key
        if key not in groups:
            groups[key] = (record,)
        elif key not in shared:
            shared[key] = [groups[key][0], record]
        else:
            shared[key].append(record)

    # Keep first-seen key order. Only repeated keys need a growing list.
    for key, group in shared.items():
        groups[key] = tuple(group)
    return EvidenceBundle(records=ordered, by_claim_key=groups)


def make_evidence_bundle(*records: EvidenceRecord) -> EvidenceBundle:
    return bundle_from_records(records)
