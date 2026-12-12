"""Immutable value types used by the UniverseOS assessment catalogs."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .identifiers import StableId
from .models import MaturityScore, TargetLevel
from .public_api_compat import bind_public_type


class CapabilityBoundary(str, Enum):
    """The ownership boundary that prevents hosted evidence leaking into OS work."""

    HOSTED_ADJACENCY = "Hosted_Adjacency"
    OS_SUBSTRATE = "OS_Substrate"


@dataclass(frozen=True, slots=True)
class TargetLevelDefinition:
    level: TargetLevel
    order: int
    title: str
    definition: str
    boundary: CapabilityBoundary


@dataclass(frozen=True, slots=True)
class MaturityRubricEntry:
    score: MaturityScore
    meaning: str


@dataclass(frozen=True, slots=True)
class ChecklistItemDefinition:
    id: StableId
    capability_id: StableId
    title: str
    mandatory: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", StableId(self.id))
        object.__setattr__(self, "capability_id", StableId(self.capability_id))
        if not self.title.strip():
            raise ValueError("checklist title must not be empty")
        if not isinstance(self.mandatory, bool):
            raise TypeError("mandatory must be a bool")


@dataclass(frozen=True, slots=True)
class CapabilityDefinition:
    id: StableId
    name: str
    target_level: TargetLevel
    boundary: CapabilityBoundary
    mandatory_for_target: bool
    checklist: tuple[ChecklistItemDefinition, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", StableId(self.id))
        if not self.name.strip():
            raise ValueError("capability name must not be empty")
        if not isinstance(self.target_level, TargetLevel):
            raise TypeError("target_level must be a TargetLevel")
        if not isinstance(self.boundary, CapabilityBoundary):
            raise TypeError("boundary must be a CapabilityBoundary")
        if not isinstance(self.mandatory_for_target, bool):
            raise TypeError("mandatory_for_target must be a bool")
        if not self.checklist:
            raise ValueError("each capability must define checklist metadata")
        if any(item.capability_id != self.id for item in self.checklist):
            raise ValueError("checklist item capability references must match their owner")


@dataclass(frozen=True, slots=True)
class InitialConclusion:
    id: StableId
    text: str
    requirement_ref: str
    overturning_evidence: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", StableId(self.id))
        for value in (self.text, self.requirement_ref, self.overturning_evidence):
            if not value.strip():
                raise ValueError("initial conclusion fields must not be empty")


@dataclass(frozen=True, slots=True)
class ConclusionEvidence:
    """A normalized repository-evidence decision gating snapshot conclusions."""

    conclusion_id: StableId
    contradicts: bool
    direct: bool
    verified: bool
    newer_than_snapshot: bool
    repository_evidence: bool = True
    accepted: bool = True
    same_scope: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "conclusion_id", StableId(self.conclusion_id))
        for field_name in (
            "contradicts",
            "direct",
            "verified",
            "newer_than_snapshot",
            "repository_evidence",
            "accepted",
            "same_scope",
        ):
            if not isinstance(getattr(self, field_name), bool):
                raise TypeError(f"{field_name} must be a bool")

    @property
    def overturns(self) -> bool:
        return all(
            (
                self.contradicts,
                self.direct,
                self.verified,
                self.newer_than_snapshot,
                self.repository_evidence,
                self.accepted,
                self.same_scope,
            )
        )


@dataclass(frozen=True, slots=True)
class EvidencePathNode:
    id: StableId
    title: str
    target_level: TargetLevel
    dependency_ids: tuple[StableId, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", StableId(self.id))
        object.__setattr__(
            self, "dependency_ids", tuple(StableId(value) for value in self.dependency_ids)
        )
        if not self.title.strip():
            raise ValueError("evidence path title must not be empty")


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.catalog"
for _public_type in (
    CapabilityBoundary,
    TargetLevelDefinition,
    MaturityRubricEntry,
    ChecklistItemDefinition,
    CapabilityDefinition,
    InitialConclusion,
    ConclusionEvidence,
    EvidencePathNode,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)
