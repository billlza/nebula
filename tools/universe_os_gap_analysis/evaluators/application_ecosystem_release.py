"""Application ownership, ecosystem, and release-engineering evaluator.

This evaluator covers Requirement 11 as a cross-cutting view over hosted
application assets. It assigns one owner to every application responsibility,
assesses ecosystem and release maturity, and preserves the hard boundary that
compiler/tooling or Linux backend SDK evidence cannot raise OS-substrate
maturity.

Immutable value objects, the responsibility catalog, the maturity catalogs, and
evidence matching are separate internal modules. This facade retains the
historical import surface consumed by tests and the preview-security evaluator.
"""

from __future__ import annotations

import typing as _typing
from dataclasses import dataclass
from enum import Enum

from .. import evidence_policy as _policy
from ..claim_guard import GuardedEvidence, guard_evidence
from ..current_evidence import is_admitted_implementation
from ..evidence import EvidenceBundle
from ..evidence_policy import strongest_status as _strongest_status
from ..identifiers import ReferenceId, StableId, reference, stable_id
from ..models import (
    CapabilityDomain,
    ClosedStrEnum,
    EvidenceKind,
    EvidenceRecord,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    Ownership,
    Severity,
    TargetLevel,
)
from . import application_ecosystem_matching as _matching
from .application_ecosystem_matching import has_preview_status as _has_preview_status
from .application_ecosystem_matching import is_scoped_release as _is_scoped_release
from .application_ecosystem_matching import match_records as _match_records
from .application_ecosystem_matching import text_ownership as _text_ownership
from .application_ecosystem_types import (
    ApplicationEcosystemReleaseEvaluation,
    ApplicationResponsibilityDraft,
    ApplicationResponsibilityItem,
    CapabilityKind,
    MaturityChecklistItem,
    MaturityDomainDraft,
    ResponsibilityGroup,
)
from .application_maturity_catalog import ECOSYSTEM_CHECKLIST, RELEASE_CHECKLIST
from .application_responsibility_catalog import APPLICATION_RESPONSIBILITIES

# Older callers also import these helpers directly from the evaluator.
Iterable = _typing.Iterable
Mapping = _typing.Mapping
_contains = _matching.contains_markers
_HOST_OWNED_MARKERS = _matching._HOST_OWNED_MARKERS
_NEBULA_OWNED_MARKERS = _matching._NEBULA_OWNED_MARKERS
_OPERATIONS_OWNED_MARKERS = _matching._OPERATIONS_OWNED_MARKERS
_PREVIEW_STATUSES = _matching._PREVIEW_STATUSES
_SCOPED_RELEASE_MARKERS = _matching._SCOPED_RELEASE_MARKERS
_SCOPED_RELEASE_STATUSES = _matching._SCOPED_RELEASE_STATUSES
_record_text = _policy.record_text

# Preserve the historical wildcard imports of this module.
__all__ = [
    "APPLICATION_RESPONSIBILITIES", "ECOSYSTEM_CHECKLIST", "RELEASE_CHECKLIST",
    "ApplicationEcosystemReleaseEvaluation", "ApplicationEcosystemReleaseEvaluator",
    "ApplicationResponsibilityDraft", "ApplicationResponsibilityItem",
    "CapabilityDomain", "CapabilityKind", "ClosedStrEnum", "Enum", "EvidenceBundle",
    "EvidenceKind", "EvidenceRecord", "EvidenceStatus", "GapCategory", "GapEntry",
    "GuardedEvidence", "Iterable", "Mapping", "MaturityChecklistItem",
    "MaturityDomainDraft", "Ownership", "ReferenceId", "ResponsibilityGroup",
    "Severity", "StableId", "TargetLevel", "annotations", "dataclass",
    "evaluate_application_ecosystem_release", "guard_evidence",
    "is_admitted_implementation", "reference", "stable_id",
]


# Parent T-level umbrella capabilities from ``catalog.CAPABILITY_DEFINITIONS``.
_PARENT_T0 = StableId("capability-t0-hosted-adjacency")
_PARENT_T1 = StableId("capability-t1-language-platform")


class ApplicationEcosystemReleaseEvaluator:
    """Evaluate Requirement 11 application, ecosystem, and release gaps."""

    def evaluate(
        self,
        bundle: EvidenceBundle,
        guarded: GuardedEvidence | None = None,
    ) -> ApplicationEcosystemReleaseEvaluation:
        if not isinstance(bundle, EvidenceBundle):
            raise TypeError("bundle must be an EvidenceBundle")
        if guarded is None:
            guarded = guard_evidence(bundle)
        if not isinstance(guarded, GuardedEvidence):
            raise TypeError("guarded must be a GuardedEvidence")

        present_permitted = {
            str(claim.evidence_id): claim.present_tense_permitted
            for claim in guarded.claims
        }

        checklist: tuple[ApplicationResponsibilityItem | MaturityChecklistItem, ...] = (
            *APPLICATION_RESPONSIBILITIES,
            *ECOSYSTEM_CHECKLIST,
            *RELEASE_CHECKLIST,
        )
        responsibility_drafts: list[ApplicationResponsibilityDraft] = []
        ecosystem_drafts: list[MaturityDomainDraft] = []
        release_drafts: list[MaturityDomainDraft] = []
        gaps: list[GapEntry] = []
        for item, matched in bundle.match_checklist(checklist):
            if isinstance(item, ApplicationResponsibilityItem):
                responsibility_drafts.append(self._assess_responsibility(item, matched))
                continue
            draft, gap = self._assess_maturity_item(
                item, matched, present_permitted
            )
            if item.group is ResponsibilityGroup.ECOSYSTEM:
                ecosystem_drafts.append(draft)
            else:
                release_drafts.append(draft)
            if gap is not None:
                gaps.append(gap)

        return ApplicationEcosystemReleaseEvaluation(
            responsibility_drafts=tuple(responsibility_drafts),
            ecosystem_drafts=tuple(ecosystem_drafts),
            release_drafts=tuple(release_drafts),
            gaps=tuple(gaps),
        )

    @staticmethod
    def _match(
        records: tuple[EvidenceRecord, ...], markers: tuple[str, ...]
    ) -> tuple[EvidenceRecord, ...]:
        return _match_records(records, markers)

    def _assess_responsibility(
        self,
        item: ApplicationResponsibilityItem,
        matched: tuple[EvidenceRecord, ...],
    ) -> ApplicationResponsibilityDraft:
        ownership, from_evidence = self._determine_ownership(item, matched)
        observed_status = _strongest_status(matched)
        supporting_ids = tuple(reference(record.id) for record in matched)
        limitations = self._responsibility_limitations(item, matched)
        return ApplicationResponsibilityDraft(
            responsibility_id=reference(item.responsibility_id),
            name=item.name,
            ownership=ownership,
            observed_status=observed_status,
            supporting_evidence_ids=supporting_ids,
            limitations=limitations,
            security_sensitive=item.security_sensitive,
            owner_from_evidence=from_evidence,
        )

    @staticmethod
    def _determine_ownership(
        item: ApplicationResponsibilityItem,
        matched: tuple[EvidenceRecord, ...],
    ) -> tuple[Ownership, bool]:
        """Assign one owner using explicit, textual, then catalog precedence."""

        declared = {
            record.scope.ownership
            for record in matched
            if record.scope.ownership is not None
        }
        if len(declared) == 1:
            return next(iter(declared)), True

        text_owners = {
            owner
            for owner in (_text_ownership(record) for record in matched)
            if owner is not None
        }
        if len(text_owners) == 1:
            return next(iter(text_owners)), True

        return item.default_ownership, False

    @staticmethod
    def _responsibility_limitations(
        item: ApplicationResponsibilityItem,
        matched: tuple[EvidenceRecord, ...],
    ) -> tuple[str, ...]:
        limitations: set[str] = set()
        for record in matched:
            limitations.update(record.limitations)
        return tuple(sorted(limitations))

    def _assess_maturity_item(
        self,
        item: MaturityChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
    ) -> tuple[MaturityDomainDraft, GapEntry | None]:
        observed_status = _strongest_status(matched)
        supporting_ids = tuple(reference(record.id) for record in matched)

        scoped_count = sum(1 for record in matched if _is_scoped_release(record))
        scoped_release_only = bool(matched) and scoped_count == len(matched)

        # Exact capability and target scope, Validated execution/source state,
        # direct implementation kind/status, and Claim Guard permission are all
        # mandatory. Missing any one condition leaves the capability unsatisfied.
        satisfied = any(
            is_admitted_implementation(
                record, str(item.capability_id), item.target_level
            )
            and present_permitted.get(str(record.id), False)
            for record in matched
        )

        substrate_promotion_blocked = scoped_count > 0
        limitations = self._maturity_limitations(
            item, matched, scoped_release_only
        )

        gap: GapEntry | None = None
        gap_ids: tuple[ReferenceId, ...] = ()
        if not satisfied:
            gap = self._build_gap(item, matched, observed_status, limitations)
            gap_ids = (reference(gap.id),)

        parent = (
            _PARENT_T0
            if item.target_level is TargetLevel.T0_HOSTED_ADJACENCY
            else _PARENT_T1
        )
        domain = CapabilityDomain(
            id=item.capability_id,
            name=item.name,
            target_level=item.target_level,
            description=(
                f"Requirement {', '.join(item.requirement_refs)} "
                f"{item.group.value} capability assessed by the application "
                "ownership/ecosystem/release evaluator."
            ),
            mandatory_for_target=True,
            parent_id=reference(parent),
            evidence_ids=supporting_ids,
            gap_ids=gap_ids,
        )

        draft = MaturityDomainDraft(
            domain=domain,
            group=item.group,
            observed_status=observed_status,
            supporting_evidence_ids=supporting_ids,
            limitations=limitations,
            satisfied=satisfied,
            security_sensitive=item.security_sensitive,
            scoped_release_only=scoped_release_only,
            substrate_promotion_blocked=substrate_promotion_blocked,
            gap_id=reference(gap.id) if gap is not None else None,
        )
        return draft, gap

    @staticmethod
    def _maturity_limitations(
        item: MaturityChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        scoped_release_only: bool,
    ) -> tuple[str, ...]:
        limitations: set[str] = set(item.non_claims)
        if scoped_release_only:
            limitations.add(
                "Release evidence is scoped to compiler/tooling or Linux backend "
                "SDK scope and cannot raise OS-substrate maturity."
            )
        for record in matched:
            limitations.update(record.limitations)
        return tuple(sorted(limitations))

    def _build_gap(
        self,
        item: MaturityChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        observed_status: EvidenceStatus,
        limitations: tuple[str, ...],
    ) -> GapEntry:
        primary = item.unsatisfied_category
        secondary: list[GapCategory] = []
        if (
            item.security_sensitive
            and _has_preview_status(matched)
            and primary is not GapCategory.ECOSYSTEM
        ):
            secondary.append(GapCategory.ECOSYSTEM)

        acceptance = tuple(item.acceptance_evidence)
        if limitations:
            acceptance += (
                "Disclosed limitations must remain recorded: "
                + "; ".join(limitations),
            )

        observed_fact = (
            f"{item.name}: no direct current implementation evidence "
            f"(strongest observed status {observed_status.value}); "
            f"authoritative source {item.authoritative_paths[0]}."
        )
        recommendation = (
            f"Provide direct implementation/execution evidence for {item.name}; "
            "scoped compiler/tooling or Linux backend SDK release evidence cannot "
            "raise OS-substrate maturity."
        )

        return GapEntry(
            id=stable_id("gap", "application", str(item.capability_id)),
            title=f"{item.name} gap",
            primary_category=primary,
            secondary_categories=tuple(secondary),
            domain_ids=(reference(item.capability_id),),
            current_status=observed_status,
            target_level=item.target_level,
            severity=self._severity(item),
            dependencies=(),
            acceptance_evidence=acceptance,
            recommended_owner_area=item.owner_area,
            dependency_criticality=1,
            safety_impact=1 if item.security_sensitive else 0,
            claim_risk=1 if item.security_sensitive else 0,
            target_unblock_value=1,
            observed_fact=observed_fact,
            recommendation=recommendation,
        )

    @staticmethod
    def _severity(item: MaturityChecklistItem) -> Severity:
        if item.security_sensitive:
            return Severity.HIGH
        if item.group is ResponsibilityGroup.RELEASE:
            return Severity.MEDIUM
        return Severity.MEDIUM


def evaluate_application_ecosystem_release(
    bundle: EvidenceBundle,
    guarded: GuardedEvidence | None = None,
) -> ApplicationEcosystemReleaseEvaluation:
    """Convenience API for the application/ecosystem/release evaluator."""

    return ApplicationEcosystemReleaseEvaluator().evaluate(bundle, guarded)
