"""Public value types for userspace, service, and shell evaluation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping

from ..identifiers import ReferenceId, StableId, reference, stable_id
from ..models import (
    CapabilityDomain,
    ClosedStrEnum,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    MaturityScore,
    TargetLevel,
)
from ..public_api_compat import bind_public_function, bind_public_type


class ProcessBoundaryStrength(ClosedStrEnum):
    """How strong the Nebula-owned process/syscall boundary evidence is."""

    ABSENT = "Absent"
    HOST_OWNED_ONLY = "HostOwnedOnly"
    NEBULA_OWNED = "NebulaOwned"


class UserspaceGateGroup(ClosedStrEnum):
    """The independent post-boot gate a T4 capability belongs to."""

    ISOLATION = "isolation"
    USERSPACE = "userspace"
    UPDATE_RECOVERY = "update-recovery"
    SHELL = "shell"


class CapabilityKind(Enum):
    """The classification rule a checklist item applies."""

    PROCESS_BOUNDARY = "process_boundary"
    USERSPACE_CAPABILITY = "userspace_capability"


@dataclass(frozen=True, slots=True)
class UserspaceChecklistItem:
    """One declarative capability check for the userspace/service/shell domain."""

    capability_id: StableId
    name: str
    gate_group: UserspaceGateGroup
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
        if not self.name.strip():
            raise ValueError("checklist name must not be empty")
        if not isinstance(self.gate_group, UserspaceGateGroup):
            raise TypeError("gate_group must be a UserspaceGateGroup")
        if not isinstance(self.kind, CapabilityKind):
            raise TypeError("kind must be a CapabilityKind")
        if not isinstance(self.unsatisfied_category, GapCategory):
            raise TypeError("unsatisfied_category must be a GapCategory")
        for name in (
            "markers",
            "authoritative_paths",
            "requirement_refs",
            "acceptance_evidence",
        ):
            value = tuple(getattr(self, name))
            if not value:
                raise ValueError(f"{name} must not be empty")
            object.__setattr__(self, name, value)
        object.__setattr__(self, "non_claims", tuple(self.non_claims))
        if not self.owner_area.strip():
            raise ValueError("owner_area must not be empty")

    @property
    def target_level(self) -> TargetLevel:
        return TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM


@dataclass(frozen=True, slots=True, kw_only=True)
class UserspaceDomainDraft:
    """A per-capability draft with its evidence and maturity classification."""

    domain: CapabilityDomain
    gate_group: UserspaceGateGroup
    observed_status: EvidenceStatus
    maturity_score: MaturityScore
    supporting_evidence_ids: tuple[ReferenceId, ...]
    limitations: tuple[str, ...]
    satisfied: bool
    nebula_owned: bool
    gap_id: ReferenceId | None

    def __post_init__(self) -> None:
        if not isinstance(self.domain, CapabilityDomain):
            raise TypeError("domain must be a CapabilityDomain")
        if not isinstance(self.gate_group, UserspaceGateGroup):
            raise TypeError("gate_group must be a UserspaceGateGroup")
        if not isinstance(self.maturity_score, MaturityScore):
            raise TypeError("maturity_score must be a MaturityScore")
        object.__setattr__(
            self,
            "supporting_evidence_ids",
            tuple(
                sorted(
                    {reference(value) for value in self.supporting_evidence_ids},
                    key=str,
                )
            ),
        )
        object.__setattr__(self, "limitations", tuple(self.limitations))
        if not isinstance(self.satisfied, bool):
            raise TypeError("satisfied must be a bool")
        if not isinstance(self.nebula_owned, bool):
            raise TypeError("nebula_owned must be a bool")
        if self.gap_id is not None:
            object.__setattr__(self, "gap_id", reference(self.gap_id))


@dataclass(frozen=True, slots=True)
class UserspaceEvaluation:
    """The evaluator output: domain drafts, gaps, and boundary classification."""

    domain_drafts: tuple[UserspaceDomainDraft, ...]
    gaps: tuple[GapEntry, ...]
    process_boundary_strength: ProcessBoundaryStrength

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "domain_drafts",
            tuple(sorted(self.domain_drafts, key=lambda draft: str(draft.domain.id))),
        )
        object.__setattr__(
            self,
            "gaps",
            tuple(sorted(self.gaps, key=lambda gap: str(gap.id))),
        )
        if not isinstance(self.process_boundary_strength, ProcessBoundaryStrength):
            raise TypeError("process_boundary_strength must be a ProcessBoundaryStrength")

    def draft_for(self, capability_id: str) -> UserspaceDomainDraft | None:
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

    def drafts_for_gate(
        self,
        gate_group: UserspaceGateGroup,
    ) -> tuple[UserspaceDomainDraft, ...]:
        return tuple(
            draft for draft in self.domain_drafts if draft.gate_group is gate_group
        )

    def gate_ids(self) -> Mapping[UserspaceGateGroup, ReferenceId]:
        """Return one independent identifier for each post-boot gate group."""

        return {group: reference(gate_id(group)) for group in UserspaceGateGroup}


def gate_id(gate_group: UserspaceGateGroup) -> StableId:
    """Stable identifier for an independent userspace gate group."""

    if not isinstance(gate_group, UserspaceGateGroup):
        raise TypeError("gate_group must be a UserspaceGateGroup")
    return stable_id("gate", "t4", gate_group.value)


# These objects historically lived in the facade. Retain their qualified names
# so imports, reprs, and existing pickle payloads remain compatible.
_PUBLIC_MODULE = "tools.universe_os_gap_analysis.evaluators.userspace_services_shell"
for _public_type in (
    ProcessBoundaryStrength,
    UserspaceGateGroup,
    CapabilityKind,
    UserspaceChecklistItem,
    UserspaceDomainDraft,
    UserspaceEvaluation,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)
bind_public_function(gate_id, _PUBLIC_MODULE)
