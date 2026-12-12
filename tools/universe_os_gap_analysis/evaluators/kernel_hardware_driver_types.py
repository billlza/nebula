"""Public value types for kernel, hardware, and driver evaluation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..identifiers import ReferenceId, StableId, reference
from ..models import CapabilityDomain, EvidenceStatus, GapEntry, MaturityScore
from ..public_api_compat import bind_public_type

# The three semantic aspects this evaluator partitions its checklist into.
ASPECT_HARDWARE = "hardware-firmware"
ASPECT_KERNEL = "kernel"
ASPECT_DRIVER = "driver-hardware-abstraction"

# Authoritative boundary/readiness documents. These are non-claim / boundary
# sources: they describe *future* responsibilities and record explicit
# non-support, so they never satisfy a present-tense implementation claim.
_DOC_KERNEL_BOUNDARY = "docs/universeos/kernel_boundary.md"
_DOC_READINESS = "docs/universeos/readiness_assessment.md"


class CapabilityAspect(Enum):
    """Which of the three Requirement-10 aspects a subsystem belongs to."""

    HARDWARE = ASPECT_HARDWARE
    KERNEL = ASPECT_KERNEL
    DRIVER = ASPECT_DRIVER


@dataclass(frozen=True, slots=True)
class SubsystemChecklistItem:
    """One declarative, independently-assessed OS-substrate subsystem."""

    capability_id: StableId
    name: str
    aspect: CapabilityAspect
    markers: tuple[str, ...]
    authoritative_paths: tuple[str, ...]
    requirement_refs: tuple[str, ...]
    acceptance_evidence: tuple[str, ...]
    non_claims: tuple[str, ...]
    owner_area: str
    dependency_criticality: int = 0
    safety_impact: int = 0
    claim_risk: int = 0
    target_unblock_value: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "capability_id", StableId(self.capability_id))
        if not self.name.strip():
            raise ValueError("checklist name must not be empty")
        if not isinstance(self.aspect, CapabilityAspect):
            raise TypeError("aspect must be a CapabilityAspect")
        for name in ("markers", "authoritative_paths", "requirement_refs", "acceptance_evidence"):
            value = tuple(getattr(self, name))
            if not value:
                raise ValueError(f"{name} must not be empty")
            object.__setattr__(self, name, value)
        object.__setattr__(self, "non_claims", tuple(self.non_claims))
        if not self.owner_area.strip():
            raise ValueError("owner_area must not be empty")
        for name in (
            "dependency_criticality",
            "safety_impact",
            "claim_risk",
            "target_unblock_value",
        ):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")


@dataclass(frozen=True, slots=True, kw_only=True)
class SubsystemDomainDraft:
    """A per-subsystem draft: domain, direct-implementation flag, and score."""

    domain: CapabilityDomain
    aspect: CapabilityAspect
    has_direct_implementation: bool
    raw_maturity_score: MaturityScore
    observed_status: EvidenceStatus
    supporting_evidence_ids: tuple[ReferenceId, ...]
    limitations: tuple[str, ...]
    gap_id: ReferenceId

    def __post_init__(self) -> None:
        if not isinstance(self.domain, CapabilityDomain):
            raise TypeError("domain must be a CapabilityDomain")
        if not isinstance(self.aspect, CapabilityAspect):
            raise TypeError("aspect must be a CapabilityAspect")
        if not isinstance(self.has_direct_implementation, bool):
            raise TypeError("has_direct_implementation must be a bool")
        if not isinstance(self.raw_maturity_score, MaturityScore):
            raise TypeError("raw_maturity_score must be a MaturityScore")
        if not isinstance(self.observed_status, EvidenceStatus):
            raise TypeError("observed_status must be an EvidenceStatus")
        # Requirement 10.6: no direct implementation evidence means score 0.
        if not self.has_direct_implementation and self.raw_maturity_score != MaturityScore.ABSENT:
            raise ValueError("a subsystem without direct implementation must score 0")
        object.__setattr__(
            self,
            "supporting_evidence_ids",
            tuple(sorted({reference(value) for value in self.supporting_evidence_ids}, key=str)),
        )
        object.__setattr__(self, "limitations", tuple(self.limitations))
        object.__setattr__(self, "gap_id", reference(self.gap_id))


@dataclass(frozen=True, slots=True)
class KernelHardwareDriverEvaluation:
    """The evaluator output: independent subsystem drafts plus their gaps."""

    domain_drafts: tuple[SubsystemDomainDraft, ...]
    gaps: tuple[GapEntry, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "domain_drafts",
            tuple(sorted(self.domain_drafts, key=lambda draft: str(draft.domain.id))),
        )
        object.__setattr__(self, "gaps", tuple(sorted(self.gaps, key=lambda gap: str(gap.id))))

    def draft_for(self, capability_id: str) -> SubsystemDomainDraft | None:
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

    def drafts_for_aspect(self, aspect: CapabilityAspect) -> tuple[SubsystemDomainDraft, ...]:
        return tuple(draft for draft in self.domain_drafts if draft.aspect is aspect)


# These types historically lived in the facade. Keep their qualified names stable
# so existing imports, reprs, and pickle payloads remain compatible.
_PUBLIC_MODULE = f"{__package__}.kernel_hardware_driver"
for _public_type in (
    CapabilityAspect,
    SubsystemChecklistItem,
    SubsystemDomainDraft,
    KernelHardwareDriverEvaluation,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)
