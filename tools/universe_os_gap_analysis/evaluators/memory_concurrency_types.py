"""Immutable public values for memory/concurrency/safety evaluation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..identifiers import ReferenceId, StableId, reference
from ..models import (
    CapabilityDomain,
    ClosedStrEnum,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    TargetLevel,
)
from ..public_api_compat import bind_public_type


class SafetyModelStrength(ClosedStrEnum):
    """How strong the ownership/borrow evidence is (Requirement 6.2)."""

    ABSENT = "Absent"
    ASSISTANCE_ONLY = "AssistanceOnly"
    NORMATIVE = "Normative"


class ConcurrencyModelStrength(ClosedStrEnum):
    """How strong the scheduler-independence evidence is (Requirement 6.4)."""

    ABSENT = "Absent"
    HOSTED_COOPERATIVE_ONLY = "HostedCooperativeOnly"
    SCHEDULER_INDEPENDENT = "SchedulerIndependent"


class CapabilityKind(Enum):
    """The classification rule a checklist item applies."""

    NORMATIVE_MODEL = "normative_model"
    SCHEDULER_INDEPENDENT = "scheduler_independent"
    LOW_LEVEL_BOUNDARY = "low_level_boundary"


@dataclass(frozen=True, slots=True)
class MemorySafetyChecklistItem:
    """One declarative capability check for the memory/concurrency/safety domain."""

    capability_id: StableId
    name: str
    target_level: TargetLevel
    parent_capability_id: StableId
    kind: CapabilityKind
    markers: tuple[str, ...]
    authoritative_paths: tuple[str, ...]
    unsatisfied_category: GapCategory
    requirement_refs: tuple[str, ...]
    acceptance_evidence: tuple[str, ...]
    non_claims: tuple[str, ...]
    owner_area: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "capability_id", StableId(self.capability_id))
        object.__setattr__(self, "parent_capability_id", StableId(self.parent_capability_id))
        if not self.name.strip():
            raise ValueError("checklist name must not be empty")
        if not isinstance(self.target_level, TargetLevel):
            raise TypeError("target_level must be a TargetLevel")
        if not isinstance(self.kind, CapabilityKind):
            raise TypeError("kind must be a CapabilityKind")
        if not isinstance(self.unsatisfied_category, GapCategory):
            raise TypeError("unsatisfied_category must be a GapCategory")
        for name in ("markers", "authoritative_paths", "requirement_refs", "acceptance_evidence"):
            value = tuple(getattr(self, name))
            if not value:
                raise ValueError(f"{name} must not be empty")
            object.__setattr__(self, name, value)
        object.__setattr__(self, "non_claims", tuple(self.non_claims))
        if not self.owner_area.strip():
            raise ValueError("owner_area must not be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class MemorySafetyDomainDraft:
    """A per-capability draft: domain, observed evidence, and classification."""

    domain: CapabilityDomain
    observed_status: EvidenceStatus
    supporting_evidence_ids: tuple[ReferenceId, ...]
    limitations: tuple[str, ...]
    satisfied: bool
    gap_id: ReferenceId | None
    safety_model_strength: SafetyModelStrength | None = None
    concurrency_model_strength: ConcurrencyModelStrength | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.domain, CapabilityDomain):
            raise TypeError("domain must be a CapabilityDomain")
        object.__setattr__(
            self,
            "supporting_evidence_ids",
            tuple(sorted({reference(value) for value in self.supporting_evidence_ids}, key=str)),
        )
        object.__setattr__(self, "limitations", tuple(self.limitations))
        if not isinstance(self.satisfied, bool):
            raise TypeError("satisfied must be a bool")
        if self.gap_id is not None:
            object.__setattr__(self, "gap_id", reference(self.gap_id))


@dataclass(frozen=True, slots=True)
class MemorySafetyEvaluation:
    """The evaluator output: domain drafts, gaps, and headline classifications."""

    domain_drafts: tuple[MemorySafetyDomainDraft, ...]
    gaps: tuple[GapEntry, ...]
    safety_model_strength: SafetyModelStrength
    concurrency_model_strength: ConcurrencyModelStrength

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "domain_drafts",
            tuple(sorted(self.domain_drafts, key=lambda draft: str(draft.domain.id))),
        )
        object.__setattr__(
            self, "gaps", tuple(sorted(self.gaps, key=lambda gap: str(gap.id)))
        )

    def draft_for(self, capability_id: str) -> MemorySafetyDomainDraft | None:
        target = str(capability_id)
        for draft in self.domain_drafts:
            if str(draft.domain.id) == target:
                return draft
        return None

    def gap_for(self, capability_id: str) -> GapEntry | None:
        target = str(capability_id)
        for gap in self.gaps:
            if target in {str(ref) for ref in gap.domain_ids}:
                return gap
        return None


# Moving the canonical type objects must not change reflection or historical
# pickle payloads. The facade re-exports these exact objects.
_PUBLIC_MODULE = "tools.universe_os_gap_analysis.evaluators.memory_concurrency_safety"
for _public_type in (
    SafetyModelStrength,
    ConcurrencyModelStrength,
    CapabilityKind,
    MemorySafetyChecklistItem,
    MemorySafetyDomainDraft,
    MemorySafetyEvaluation,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)


__all__ = [
    "CapabilityKind",
    "ConcurrencyModelStrength",
    "MemorySafetyChecklistItem",
    "MemorySafetyDomainDraft",
    "MemorySafetyEvaluation",
    "SafetyModelStrength",
]
