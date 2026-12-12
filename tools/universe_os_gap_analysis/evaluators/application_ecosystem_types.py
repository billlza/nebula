"""Immutable types for application, ecosystem, and release evaluation.

This module contains only closed enums and frozen result/catalog value objects.
Catalog data and evidence-matching policy live in separate modules so importing
the types does not construct the evaluator or create a dependency cycle.
"""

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
    Ownership,
    TargetLevel,
)
from ..public_api_compat import bind_public_type


class ResponsibilityGroup(ClosedStrEnum):
    """Which Requirement 11 concern a checklist item belongs to."""

    APPLICATION = "application"
    ECOSYSTEM = "ecosystem"
    RELEASE = "release"


class CapabilityKind(Enum):
    """The classification rule a checklist item applies."""

    OWNERSHIP = "ownership"
    ECOSYSTEM_CAPABILITY = "ecosystem_capability"
    RELEASE_CAPABILITY = "release_capability"


@dataclass(frozen=True, slots=True)
class ApplicationResponsibilityItem:
    """One application responsibility with a default owner."""

    responsibility_id: StableId
    name: str
    default_ownership: Ownership
    markers: tuple[str, ...]
    authoritative_paths: tuple[str, ...]
    requirement_refs: tuple[str, ...]
    security_sensitive: bool
    owner_area: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "responsibility_id", StableId(self.responsibility_id))
        if not self.name.strip():
            raise ValueError("responsibility name must not be empty")
        if not isinstance(self.default_ownership, Ownership):
            raise TypeError("default_ownership must be an Ownership")
        for name in ("markers", "authoritative_paths", "requirement_refs"):
            value = tuple(getattr(self, name))
            if not value:
                raise ValueError(f"{name} must not be empty")
            object.__setattr__(self, name, value)
        if not isinstance(self.security_sensitive, bool):
            raise TypeError("security_sensitive must be a bool")
        if not self.owner_area.strip():
            raise ValueError("owner_area must not be empty")


@dataclass(frozen=True, slots=True)
class MaturityChecklistItem:
    """One ecosystem or release-engineering capability check."""

    capability_id: StableId
    name: str
    group: ResponsibilityGroup
    kind: CapabilityKind
    target_level: TargetLevel
    markers: tuple[str, ...]
    authoritative_paths: tuple[str, ...]
    unsatisfied_category: GapCategory
    requirement_refs: tuple[str, ...]
    acceptance_evidence: tuple[str, ...]
    non_claims: tuple[str, ...]
    security_sensitive: bool
    owner_area: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "capability_id", StableId(self.capability_id))
        if not self.name.strip():
            raise ValueError("checklist name must not be empty")
        if not isinstance(self.group, ResponsibilityGroup):
            raise TypeError("group must be a ResponsibilityGroup")
        if not isinstance(self.kind, CapabilityKind):
            raise TypeError("kind must be a CapabilityKind")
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
        if not isinstance(self.security_sensitive, bool):
            raise TypeError("security_sensitive must be a bool")
        if not self.owner_area.strip():
            raise ValueError("owner_area must not be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class ApplicationResponsibilityDraft:
    """A responsibility with exactly one assigned owner."""

    responsibility_id: ReferenceId
    name: str
    ownership: Ownership
    observed_status: EvidenceStatus
    supporting_evidence_ids: tuple[ReferenceId, ...]
    limitations: tuple[str, ...]
    security_sensitive: bool
    owner_from_evidence: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "responsibility_id", reference(self.responsibility_id))
        if not isinstance(self.ownership, Ownership):
            raise TypeError("ownership must be an Ownership")
        if not isinstance(self.observed_status, EvidenceStatus):
            raise TypeError("observed_status must be an EvidenceStatus")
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
        for name in ("security_sensitive", "owner_from_evidence"):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"{name} must be a bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class MaturityDomainDraft:
    """A per-capability draft for an ecosystem or release domain."""

    domain: CapabilityDomain
    group: ResponsibilityGroup
    observed_status: EvidenceStatus
    supporting_evidence_ids: tuple[ReferenceId, ...]
    limitations: tuple[str, ...]
    satisfied: bool
    security_sensitive: bool
    scoped_release_only: bool
    substrate_promotion_blocked: bool
    gap_id: ReferenceId | None

    def __post_init__(self) -> None:
        if not isinstance(self.domain, CapabilityDomain):
            raise TypeError("domain must be a CapabilityDomain")
        if not isinstance(self.group, ResponsibilityGroup):
            raise TypeError("group must be a ResponsibilityGroup")
        if not isinstance(self.observed_status, EvidenceStatus):
            raise TypeError("observed_status must be an EvidenceStatus")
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
        for name in (
            "satisfied",
            "security_sensitive",
            "scoped_release_only",
            "substrate_promotion_blocked",
        ):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"{name} must be a bool")
        if self.gap_id is not None:
            object.__setattr__(self, "gap_id", reference(self.gap_id))


@dataclass(frozen=True, slots=True)
class ApplicationEcosystemReleaseEvaluation:
    """Ownership drafts, ecosystem/release drafts, and resulting gaps."""

    responsibility_drafts: tuple[ApplicationResponsibilityDraft, ...]
    ecosystem_drafts: tuple[MaturityDomainDraft, ...]
    release_drafts: tuple[MaturityDomainDraft, ...]
    gaps: tuple[GapEntry, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "responsibility_drafts",
            tuple(
                sorted(
                    self.responsibility_drafts,
                    key=lambda draft: str(draft.responsibility_id),
                )
            ),
        )
        object.__setattr__(
            self,
            "ecosystem_drafts",
            tuple(sorted(self.ecosystem_drafts, key=lambda draft: str(draft.domain.id))),
        )
        object.__setattr__(
            self,
            "release_drafts",
            tuple(sorted(self.release_drafts, key=lambda draft: str(draft.domain.id))),
        )
        object.__setattr__(
            self,
            "gaps",
            tuple(sorted(self.gaps, key=lambda gap: str(gap.id))),
        )

    def responsibility_for(
        self, responsibility_id: str
    ) -> ApplicationResponsibilityDraft | None:
        target = str(responsibility_id)
        for draft in self.responsibility_drafts:
            if str(draft.responsibility_id) == target:
                return draft
        return None

    def ownership_for(self, responsibility_id: str) -> Ownership | None:
        draft = self.responsibility_for(responsibility_id)
        return draft.ownership if draft is not None else None

    def responsibilities_owned_by(
        self, ownership: Ownership
    ) -> tuple[ApplicationResponsibilityDraft, ...]:
        if not isinstance(ownership, Ownership):
            raise TypeError("ownership must be an Ownership")
        return tuple(
            draft for draft in self.responsibility_drafts if draft.ownership is ownership
        )

    def maturity_drafts(self) -> tuple[MaturityDomainDraft, ...]:
        return self.ecosystem_drafts + self.release_drafts

    def ecosystem_draft_for(self, capability_id: str) -> MaturityDomainDraft | None:
        target = str(capability_id)
        for draft in self.maturity_drafts():
            if str(draft.domain.id) == target:
                return draft
        return None

    def security_sensitive_drafts(self) -> tuple[MaturityDomainDraft, ...]:
        """Return security-sensitive ecosystem and release drafts."""

        return tuple(
            draft for draft in self.maturity_drafts() if draft.security_sensitive
        )

    def security_sensitive_responsibilities(
        self,
    ) -> tuple[ApplicationResponsibilityDraft, ...]:
        """Return security-sensitive application responsibilities."""

        return tuple(
            draft for draft in self.responsibility_drafts if draft.security_sensitive
        )

    def gap_for(self, capability_id: str) -> GapEntry | None:
        target = str(capability_id)
        for gap in self.gaps:
            if target in {str(ref) for ref in gap.domain_ids}:
                return gap
        return None


# These types were historically defined by the facade module. Preserve that
# identity for pickle payloads and reflection while the facade re-exports them.
_LEGACY_MODULE = (
    "tools.universe_os_gap_analysis.evaluators.application_ecosystem_release"
)
for _public_type in (
    ResponsibilityGroup,
    CapabilityKind,
    ApplicationResponsibilityItem,
    MaturityChecklistItem,
    ApplicationResponsibilityDraft,
    MaturityDomainDraft,
    ApplicationEcosystemReleaseEvaluation,
):
    bind_public_type(_public_type, _LEGACY_MODULE)


__all__ = [
    "ApplicationEcosystemReleaseEvaluation",
    "ApplicationResponsibilityDraft",
    "ApplicationResponsibilityItem",
    "CapabilityKind",
    "MaturityChecklistItem",
    "MaturityDomainDraft",
    "ResponsibilityGroup",
]
