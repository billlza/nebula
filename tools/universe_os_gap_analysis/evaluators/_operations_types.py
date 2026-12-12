"""Shared types for the observability, security, and reliability evaluator.

This module owns only stable public models and identifiers.  It deliberately
does not import the checklist catalog or evaluator implementation, keeping the
dependency direction one-way for the per-group specification modules.
"""

from __future__ import annotations

from dataclasses import dataclass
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


_PUBLIC_MODULE = (
    "tools.universe_os_gap_analysis.evaluators."
    "observability_security_reliability"
)


class AssessmentScope(ClosedStrEnum):
    """Whether a capability is compiler/hosted-service or OS-substrate."""

    #: Compiler diagnostics / hosted-service observability, hosted supply-chain
    #: tooling, or hosted reproducibility. Satisfiable by hosted evidence.
    COMPILER_HOSTED = "CompilerHosted"
    #: Boot / kernel / driver / userspace observability, OS security, or OS
    #: reliability. Never satisfiable by hosted / scoped-release evidence.
    OS_SUBSTRATE = "OsSubstrate"


class OperationsGroup(ClosedStrEnum):
    """The operations capability group a checklist item belongs to."""

    OBSERVABILITY = "observability"
    SECURITY = "security"
    RELIABILITY = "reliability"


class OperationsScopeStrength(ClosedStrEnum):
    """Headline classification of the strongest OS-substrate operations evidence."""

    #: No OS-substrate observability/security/reliability implementation exists.
    ABSENT = "Absent"
    #: Only compiler / hosted-service operations evidence exists (T0/T1 scope).
    COMPILER_HOSTED_ONLY = "CompilerHostedOnly"
    #: A direct, non-hosted OS-substrate operations implementation exists.
    OS_SUBSTRATE = "OsSubstrate"


# Map each target level to its parent (T-level umbrella) capability from
# ``catalog.CAPABILITY_DEFINITIONS`` for later reconciliation.
PARENT_BY_TARGET: Mapping[TargetLevel, StableId] = {
    TargetLevel.T0_HOSTED_ADJACENCY: StableId("capability-t0-hosted-adjacency"),
    TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM: StableId(
        "capability-t1-language-platform"
    ),
    TargetLevel.T2_FREESTANDING_SUBSTRATE: StableId(
        "capability-t2-freestanding-substrate"
    ),
    TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION: StableId(
        "capability-t3-kernel-foundation"
    ),
    TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM: StableId(
        "capability-t4-userspace-platform"
    ),
    TargetLevel.T5_OPERABLE_UNIVERSE_OS: StableId("capability-t5-operable-os"),
}


@dataclass(frozen=True, slots=True)
class OperationsChecklistItem:
    """One declarative capability check for the operations domain."""

    capability_id: StableId
    name: str
    group: OperationsGroup
    scope: AssessmentScope
    target_level: TargetLevel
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
        if not isinstance(self.group, OperationsGroup):
            raise TypeError("group must be an OperationsGroup")
        if not isinstance(self.scope, AssessmentScope):
            raise TypeError("scope must be an AssessmentScope")
        if not isinstance(self.target_level, TargetLevel):
            raise TypeError("target_level must be a TargetLevel")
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


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationsDomainDraft:
    """A per-capability draft: domain, observed evidence, and classification."""

    domain: CapabilityDomain
    group: OperationsGroup
    scope: AssessmentScope
    observed_status: EvidenceStatus
    maturity_score: MaturityScore
    supporting_evidence_ids: tuple[ReferenceId, ...]
    limitations: tuple[str, ...]
    satisfied: bool
    gap_id: ReferenceId | None

    def __post_init__(self) -> None:
        if not isinstance(self.domain, CapabilityDomain):
            raise TypeError("domain must be a CapabilityDomain")
        if not isinstance(self.group, OperationsGroup):
            raise TypeError("group must be an OperationsGroup")
        if not isinstance(self.scope, AssessmentScope):
            raise TypeError("scope must be an AssessmentScope")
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
        if self.gap_id is not None:
            object.__setattr__(self, "gap_id", reference(self.gap_id))


@dataclass(frozen=True, slots=True)
class OperationsEvaluation:
    """The evaluator output: domain drafts, gaps, and the OS-substrate headline."""

    domain_drafts: tuple[OperationsDomainDraft, ...]
    gaps: tuple[GapEntry, ...]
    os_substrate_strength: OperationsScopeStrength

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "domain_drafts",
            tuple(sorted(self.domain_drafts, key=lambda draft: str(draft.domain.id))),
        )
        object.__setattr__(
            self, "gaps", tuple(sorted(self.gaps, key=lambda gap: str(gap.id)))
        )
        if not isinstance(self.os_substrate_strength, OperationsScopeStrength):
            raise TypeError("os_substrate_strength must be an OperationsScopeStrength")

    def draft_for(self, capability_id: str) -> OperationsDomainDraft | None:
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

    def drafts_for_group(
        self, group: OperationsGroup
    ) -> tuple[OperationsDomainDraft, ...]:
        return tuple(draft for draft in self.domain_drafts if draft.group is group)

    def gate_ids(self) -> Mapping[OperationsGroup, ReferenceId]:
        """Independent operations gate identifiers, one per group."""

        return {group: reference(gate_id(group)) for group in OperationsGroup}


def gate_id(group: OperationsGroup) -> StableId:
    """Stable identifier for an independent operations gate group."""

    if not isinstance(group, OperationsGroup):
        raise TypeError("group must be an OperationsGroup")
    return stable_id("gate", "operations", group.value)


for _public_type in (
    AssessmentScope,
    OperationsGroup,
    OperationsScopeStrength,
    OperationsChecklistItem,
    OperationsDomainDraft,
    OperationsEvaluation,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)
bind_public_function(gate_id, _PUBLIC_MODULE)


__all__ = [
    "AssessmentScope",
    "OperationsChecklistItem",
    "OperationsDomainDraft",
    "OperationsEvaluation",
    "OperationsGroup",
    "OperationsScopeStrength",
    "PARENT_BY_TARGET",
    "gate_id",
]
