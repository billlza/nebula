"""Source inventory and evidence models for gap analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .identifiers import ReferenceId, RepositoryPath, StableId, reference
from .model_enums import (
    ConfidenceRating,
    EvidenceKind,
    EvidenceStatus,
    ExecutionState,
    LocationKind,
    Ownership,
    RevisionOrigin,
    SourceCategory,
    TargetLevel,
    VerificationState,
)
from .model_normalization import (
    _bind_public_types,
    _enum_values,
    _normalize_id,
    _references,
    _require_enum,
    _require_text,
    _strings,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SourceLocation:
    kind: LocationKind
    value: str

    def __post_init__(self) -> None:
        _require_enum("kind", self.kind, LocationKind)
        _require_text("value", self.value)


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceScope:
    capability_ids: tuple[ReferenceId, ...] = ()
    target_levels: tuple[TargetLevel, ...] = ()
    platforms: tuple[str, ...] = ()
    ownership: Ownership | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "capability_ids", _references(self.capability_ids))
        object.__setattr__(self, "target_levels", _enum_values(self.target_levels, TargetLevel))
        object.__setattr__(self, "platforms", _strings(self.platforms))
        if self.ownership is not None:
            _require_enum("ownership", self.ownership, Ownership)


@dataclass(frozen=True, slots=True, kw_only=True)
class SourceInventoryEntry:
    id: StableId
    category: SourceCategory
    path: RepositoryPath
    revision_origin: RevisionOrigin
    inspected: bool
    execution_state: ExecutionState
    content_hash: str
    stable_anchors: tuple[str, ...]
    execution_detail: str | None = None

    def __post_init__(self) -> None:
        _normalize_id(self)
        _require_enum("category", self.category, SourceCategory)
        _require_enum("revision_origin", self.revision_origin, RevisionOrigin)
        _require_enum("execution_state", self.execution_state, ExecutionState)
        object.__setattr__(self, "path", RepositoryPath(self.path))
        object.__setattr__(self, "stable_anchors", _strings(self.stable_anchors))
        _require_text("content_hash", self.content_hash)
        if not isinstance(self.inspected, bool):
            raise TypeError("inspected must be a bool")
        if self.execution_detail is not None:
            _require_text("execution_detail", self.execution_detail)


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceRecord:
    id: StableId
    claim_key: str
    claim: str
    status: EvidenceStatus
    source_path: RepositoryPath
    location: SourceLocation
    revision_ref: ReferenceId
    origin: RevisionOrigin
    evidence_kind: EvidenceKind
    confidence: ConfidenceRating
    scope: EvidenceScope
    limitations: tuple[str, ...]
    trust_assumptions: tuple[str, ...]
    verification_state: VerificationState
    related_evidence_ids: tuple[ReferenceId, ...] = ()

    def __post_init__(self) -> None:
        _normalize_id(self)
        for name, enum_type in (
            ("status", EvidenceStatus), ("origin", RevisionOrigin),
            ("evidence_kind", EvidenceKind), ("confidence", ConfidenceRating),
            ("verification_state", VerificationState),
        ):
            _require_enum(name, getattr(self, name), enum_type)
        _require_text("claim_key", self.claim_key)
        _require_text("claim", self.claim)
        object.__setattr__(self, "source_path", RepositoryPath(self.source_path))
        object.__setattr__(self, "revision_ref", reference(self.revision_ref))
        object.__setattr__(self, "limitations", _strings(self.limitations))
        object.__setattr__(self, "trust_assumptions", _strings(self.trust_assumptions))
        object.__setattr__(self, "related_evidence_ids", _references(self.related_evidence_ids))
        if not isinstance(self.location, SourceLocation):
            raise TypeError("location must be a SourceLocation")
        if not isinstance(self.scope, EvidenceScope):
            raise TypeError("scope must be an EvidenceScope")


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceConflict:
    id: StableId
    claim_key: str
    evidence_ids: tuple[ReferenceId, ...]
    incompatible_values: tuple[str, ...]
    locations: tuple[SourceLocation, ...]
    blocking: bool
    winner: None = field(default=None, init=False)
    confidence: ConfidenceRating = field(default=ConfidenceRating.LOW, init=False)

    def __post_init__(self) -> None:
        _normalize_id(self)
        _require_text("claim_key", self.claim_key)
        object.__setattr__(self, "evidence_ids", _references(self.evidence_ids, minimum=2))
        object.__setattr__(self, "incompatible_values", _strings(self.incompatible_values, minimum=2))
        object.__setattr__(self, "locations", _sorted_locations(self.locations, minimum=2))
        if not isinstance(self.blocking, bool):
            raise TypeError("blocking must be a bool")


def _sorted_locations(
    values: Iterable[SourceLocation], *, minimum: int = 0
) -> tuple[SourceLocation, ...]:
    normalized = tuple(values)
    if not all(isinstance(value, SourceLocation) for value in normalized):
        raise TypeError("locations must contain SourceLocation values")
    distinct = {(value.kind.value, value.value): value for value in normalized}
    result = tuple(distinct[key] for key in sorted(distinct))
    if len(result) < minimum:
        raise ValueError(f"expected at least {minimum} distinct locations")
    return result


_sorted_locations.__module__ = "tools.universe_os_gap_analysis.models"

_bind_public_types(
    SourceLocation,
    EvidenceScope,
    SourceInventoryEntry,
    EvidenceRecord,
    EvidenceConflict,
)
