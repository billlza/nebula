"""Core evidence candidate, bundle, status, and conflict models."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from itertools import compress
from typing import Never, Protocol, TypeVar

from .evidence_policy import IMPLEMENTED_STATUSES, record_text
from .identifiers import RepositoryPath, reference, stable_id
from .models import (
    EvidenceConflict,
    EvidenceKind,
    EvidenceRecord,
    EvidenceScope,
    EvidenceStatus,
    RevisionOrigin,
    SourceLocation,
    VerificationState,
)
from .public_api_compat import bind_public_function, bind_public_type

_PUBLIC_MODULE = f"{__package__}.evidence"


def decide_status(
    *,
    source_path: str | None,
    plan_only: bool,
    negative_claim: bool,
    audited_absence: bool,
    proposed_status: EvidenceStatus | None = None,
) -> EvidenceStatus:
    """Apply the fail-closed base status decision order."""

    if proposed_status is not None and not isinstance(proposed_status, EvidenceStatus):
        raise TypeError("proposed_status must be an EvidenceStatus or None")
    if (
        proposed_status is EvidenceStatus.UNSUPPORTED
        and not (negative_claim or audited_absence)
    ):
        raise ValueError(
            "Unsupported requires an explicit non-claim/negative gate or audited absence"
        )
    if source_path is None:
        return EvidenceStatus.UNKNOWN
    if plan_only:
        return EvidenceStatus.PLANNED
    if negative_claim or audited_absence:
        return EvidenceStatus.UNSUPPORTED
    return proposed_status if proposed_status is not None else EvidenceStatus.UNKNOWN


@dataclass(frozen=True, slots=True, kw_only=True)
class ClaimInput:
    """A normalized, pre-classification evidence candidate for one claim key."""

    claim_key: str
    claim: str
    evidence_kind: EvidenceKind
    origin: RevisionOrigin
    source_path: str | None
    location: SourceLocation | None = None
    scope: EvidenceScope = field(default_factory=EvidenceScope)
    proposed_status: EvidenceStatus | None = None
    plan_only: bool = False
    negative_claim: bool = False
    audited_absence: bool = False
    verification_state: VerificationState = VerificationState.NOT_RUN
    limitations: tuple[str, ...] = ()
    trust_assumptions: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.claim_key, str) or not self.claim_key.strip():
            raise ValueError("claim_key must be a non-empty string")
        if not isinstance(self.claim, str) or not self.claim.strip():
            raise ValueError("claim must be a non-empty string")
        if not isinstance(self.evidence_kind, EvidenceKind):
            raise TypeError("evidence_kind must be an EvidenceKind")
        if not isinstance(self.origin, RevisionOrigin):
            raise TypeError("origin must be a RevisionOrigin")
        if self.source_path is not None:
            object.__setattr__(self, "source_path", RepositoryPath(self.source_path))
        if self.location is not None and not isinstance(self.location, SourceLocation):
            raise TypeError("location must be a SourceLocation or None")
        if not isinstance(self.scope, EvidenceScope):
            raise TypeError("scope must be an EvidenceScope")
        if not isinstance(self.verification_state, VerificationState):
            raise TypeError("verification_state must be a VerificationState")
        for name in ("plan_only", "negative_claim", "audited_absence"):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"{name} must be a bool")

    @property
    def status(self) -> EvidenceStatus:
        return decide_status(
            source_path=self.source_path,
            plan_only=self.plan_only,
            negative_claim=self.negative_claim,
            audited_absence=self.audited_absence,
            proposed_status=self.proposed_status,
        )


class _MarkedItem(Protocol):
    @property
    def markers(self) -> tuple[str, ...]: ...


_Item = TypeVar("_Item", bound=_MarkedItem)


# Bound the number of byte masks and normalized strings held concurrently.
_CHECKLIST_BATCH = 64
_RECORD_BLOCK = 64
_Entries = list[tuple[int, str]]


def _normalized_blocks(records: tuple[EvidenceRecord, ...]) -> Iterator[_Entries]:
    for start in range(0, len(records), _RECORD_BLOCK):
        yield [
            (index, record_text(records[index]))
            for index in range(start, min(start + _RECORD_BLOCK, len(records)))
        ]


def _match_batch(
    records: tuple[EvidenceRecord, ...], items: tuple[_Item, ...], blocks: Iterable[_Entries]
) -> Iterator[tuple[_Item, tuple[EvidenceRecord, ...]]]:
    # Keep one byte per record instead of a reference for every hit.
    groups = [(item.markers, bytearray(len(records))) for item in items]
    for entries in blocks:
        for markers, mask in groups:
            if not markers:
                continue
            for index, text in entries:
                for marker in markers:
                    if marker in text:
                        mask[index] = 1
                        break
    for item, (_, mask) in zip(items, groups, strict=True):
        # Avoid walking all records a second time for empty groups.
        yield item, tuple(compress(records, mask)) if 1 in mask else ()


class _ClaimIndex(dict[str, tuple[EvidenceRecord, ...]]):
    """Read-only groups that retain recursive dataclasses.asdict conversion."""

    __slots__ = ("_initialized",)

    def __init__(
        self,
        groups: Mapping[str, tuple[EvidenceRecord, ...]]
        | Iterable[tuple[str, tuple[EvidenceRecord, ...]]],
    ) -> None:
        if hasattr(self, "_initialized"):
            raise TypeError("evidence groups are read-only")
        super().__init__(groups)
        self._initialized = True

    def _readonly(self, *args: object, **kwargs: object) -> Never:
        raise TypeError("evidence groups are read-only")

    __setitem__ = __delitem__ = __ior__ = _readonly
    clear = pop = popitem = setdefault = update = _readonly

    def __reduce__(self) -> tuple[type[dict], tuple[dict[str, tuple[EvidenceRecord, ...]]]]:
        return dict, (dict(self),)


@dataclass(frozen=True, slots=True)
class EvidenceBundle:
    """Deduplicated evidence records grouped by stable claim key."""

    records: tuple[EvidenceRecord, ...]
    by_claim_key: Mapping[str, tuple[EvidenceRecord, ...]]

    def __post_init__(self) -> None:
        self._set_records(self.records, self.by_claim_key)

    def _set_records(
        self,
        records: tuple[EvidenceRecord, ...],
        index: Mapping[str, tuple[EvidenceRecord, ...]],
    ) -> None:
        records = tuple(records)
        if not isinstance(index, Mapping):
            raise TypeError("by_claim_key must be a mapping")
        remaining = {
            record.id: record for record in records if isinstance(record, EvidenceRecord)
        }
        if len(remaining) != len(records):
            if not all(isinstance(item, EvidenceRecord) for item in records):
                raise TypeError("records must contain EvidenceRecord values")
            raise ValueError("records must not contain duplicate evidence IDs")

        # Checklist matching reads records, while conflict detection reads the
        # index. Both views must contain the same evidence exactly once.
        groups = dict(index)
        for key, entries in groups.items():
            if type(entries) is not tuple:
                entries = groups[key] = tuple(entries)
            if not entries:
                raise ValueError("by_claim_key must not contain empty groups")
            for record in entries:
                if not isinstance(record, EvidenceRecord):
                    raise TypeError("by_claim_key must contain EvidenceRecord values")
                expected = remaining.pop(record.id, None)
                if record.claim_key != key or (record is not expected and record != expected):
                    raise ValueError("by_claim_key must group each record under its claim key")
        if remaining:
            raise ValueError("by_claim_key must include every record")
        object.__setattr__(self, "records", records)
        object.__setattr__(self, "by_claim_key", _ClaimIndex(groups))

    # Keep the original two-field slot order. Unpickling skips __post_init__.
    def __getstate__(
        self,
    ) -> tuple[tuple[EvidenceRecord, ...], dict[str, tuple[EvidenceRecord, ...]]]:
        return self.records, dict(self.by_claim_key)

    def __setstate__(
        self,
        state: tuple[tuple[EvidenceRecord, ...], Mapping[str, tuple[EvidenceRecord, ...]]],
    ) -> None:
        self._set_records(*state)

    @property
    def claim_keys(self) -> tuple[str, ...]:
        return tuple(sorted(self.by_claim_key))

    def match_checklist(
        self, items: Iterable[_Item]
    ) -> Iterator[tuple[_Item, tuple[EvidenceRecord, ...]]]:
        """Group records by literal marker, preserving item and evidence order."""

        if isinstance(items, tuple):
            for start in range(0, len(items), _CHECKLIST_BATCH):
                batch = items[start : start + _CHECKLIST_BATCH]
                blocks = _normalized_blocks(self.records)
                yield from _match_batch(self.records, batch, blocks)
            return

        # Reading ahead can consume mutable or single-pass inputs too early.
        # Reuse the normalized text across items, only for this iteration.
        cached = tuple(_normalized_blocks(self.records))
        for item in items:
            yield from _match_batch(self.records, (item,), cached)

    def records_for(self, claim_key: str) -> tuple[EvidenceRecord, ...]:
        return self.by_claim_key.get(claim_key, ())


def _claim_polarity(status: EvidenceStatus) -> str | None:
    if status in IMPLEMENTED_STATUSES:
        return "implemented"
    if status is EvidenceStatus.PLANNED:
        return "planned"
    if status is EvidenceStatus.UNSUPPORTED:
        return "unsupported"
    return None


class EvidenceConflictDetector:
    """Detect incompatible claims without selecting a winning record."""

    def detect(self, bundle: EvidenceBundle) -> tuple[EvidenceConflict, ...]:
        if not isinstance(bundle, EvidenceBundle):
            raise TypeError("bundle must be an EvidenceBundle")
        conflicts: list[EvidenceConflict] = []
        for claim_key, records in bundle.by_claim_key.items():
            if len(records) < 2:
                continue
            assertive: list[EvidenceRecord] = []
            polarities: set[str] = set()
            for record in records:
                polarity = _claim_polarity(record.status)
                if polarity is not None:
                    assertive.append(record)
                    polarities.add(polarity)
            if len(polarities) >= 2:
                conflicts.append(self._build_conflict(claim_key, tuple(assertive)))
        return tuple(sorted(conflicts, key=lambda conflict: str(conflict.id)))

    @staticmethod
    def _build_conflict(
        claim_key: str, records: tuple[EvidenceRecord, ...]
    ) -> EvidenceConflict:
        return EvidenceConflict(
            id=stable_id("conflict", claim_key),
            claim_key=claim_key,
            evidence_ids=tuple(reference(record.id) for record in records),
            incompatible_values=tuple(record.status.value for record in records),
            locations=tuple(record.location for record in records),
            blocking=any(record.status in IMPLEMENTED_STATUSES for record in records),
        )


def detect_evidence_conflicts(bundle: EvidenceBundle) -> tuple[EvidenceConflict, ...]:
    """Convenience API for lossless, order-independent conflict detection."""

    return EvidenceConflictDetector().detect(bundle)


for _public_type in (ClaimInput, EvidenceBundle, EvidenceConflictDetector):
    bind_public_type(_public_type, _PUBLIC_MODULE)
for _public_function in (decide_status, detect_evidence_conflicts):
    bind_public_function(_public_function, _PUBLIC_MODULE)


__all__ = [
    "ClaimInput",
    "EvidenceBundle",
    "EvidenceConflictDetector",
    "decide_status",
    "detect_evidence_conflicts",
]
