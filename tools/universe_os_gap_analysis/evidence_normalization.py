"""Canonical evidence-record normalization and sibling cross-linking."""

from __future__ import annotations

from collections.abc import Iterable

from .evidence_core import ClaimInput, EvidenceBundle
from .identifiers import ReferenceId, RepositoryPath, StableId, reference, stable_id
from .models import (
    ConfidenceRating,
    EvidenceRecord,
    EvidenceStatus,
    LocationKind,
    SourceLocation,
    VerificationState,
)


def _record_id(candidate: ClaimInput) -> StableId:
    location = candidate.location
    return stable_id(
        "evidence",
        candidate.claim_key,
        candidate.source_path or "",
        candidate.evidence_kind.value,
        candidate.origin.value,
        location.kind.value if location is not None else "",
        location.value if location is not None else "",
    )


def _base_confidence(
    status: EvidenceStatus, verification_state: VerificationState
) -> ConfidenceRating:
    if status is EvidenceStatus.UNKNOWN:
        return ConfidenceRating.LOW
    if verification_state is VerificationState.VALIDATED:
        return ConfidenceRating.HIGH
    return ConfidenceRating.MEDIUM


def _file_location(source_path: str) -> SourceLocation:
    return SourceLocation(kind=LocationKind.HEADING, value=f"File:{source_path}")


def _build_record(
    record_id: StableId,
    candidate: ClaimInput,
    revision_ref: ReferenceId,
    related: tuple[ReferenceId, ...],
) -> EvidenceRecord:
    source_path = candidate.source_path
    if source_path is None:
        raise ValueError(
            f"pathless claim {candidate.claim_key!r} cannot become an EvidenceRecord"
        )
    if not isinstance(source_path, RepositoryPath):
        raise TypeError("claim source path was not normalized")
    status = candidate.status
    return EvidenceRecord(
        id=record_id,
        claim_key=candidate.claim_key,
        claim=candidate.claim,
        status=status,
        source_path=source_path,
        location=candidate.location or _file_location(source_path),
        revision_ref=revision_ref,
        origin=candidate.origin,
        evidence_kind=candidate.evidence_kind,
        confidence=_base_confidence(status, candidate.verification_state),
        scope=candidate.scope,
        limitations=candidate.limitations,
        trust_assumptions=candidate.trust_assumptions,
        verification_state=candidate.verification_state,
        related_evidence_ids=related,
    )


def normalize_evidence(
    inputs: Iterable[ClaimInput], revision_ref: ReferenceId
) -> EvidenceBundle:
    """Deduplicate candidates, then cross-link every same-claim sibling."""

    canonical: dict[StableId, ClaimInput] = {}
    ids_by_key: dict[str, list[StableId]] = {}
    for candidate in inputs:
        record_id = _record_id(candidate)
        if record_id in canonical:
            continue
        canonical[record_id] = candidate
        ids_by_key.setdefault(candidate.claim_key, []).append(record_id)

    # Most keys have no siblings. For larger groups, convert each stable ID
    # once before building the ordered links between records.
    siblings = {
        key: tuple(map(reference, ids))
        for key, ids in ids_by_key.items()
        if len(ids) > 1
    }
    records = [
        _build_record(
            record_id,
            candidate,
            revision_ref,
            tuple(
                other
                for other in siblings.get(candidate.claim_key, ())
                if other != record_id
            ),
        )
        for record_id, candidate in canonical.items()
    ]
    records.sort(key=lambda item: str(item.id))
    grouped: dict[str, list[EvidenceRecord]] = {key: [] for key in ids_by_key}
    for record in records:
        grouped[record.claim_key].append(record)
    by_claim_key = {key: tuple(grouped[key]) for key in sorted(grouped)}
    return EvidenceBundle(records=tuple(records), by_claim_key=by_claim_key)


__all__ = ["normalize_evidence"]
