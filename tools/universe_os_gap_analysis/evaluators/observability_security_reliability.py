"""Debugging, observability, security, and reliability evaluator (Task 7.3).

The evaluator covers Requirement 9.1-9.5 while preserving the central scope
boundary: compiler diagnostics and hosted-service observability are not boot,
kernel, driver, or userspace observability.  Hosted and scoped-release evidence
can satisfy only its declared hosted capability and cannot promote an
OS-substrate capability.

The public models and checklist remain re-exported from this module for API
compatibility.  Their implementations live in focused internal modules so the
catalog, result types, and matching/evaluation policy have one owner each.

Requirement 9.5 reuses the trust auditor and surfaces disclosed trusted-tool,
cooperative-descendant, caller-controlled-directory, and host-security-service
assumptions as limitations.  Nothing here mutates evidence, assigns hard-gate
scores, ranks gaps, renders output, or weakens evidence admission.
"""

from __future__ import annotations

# Compatibility imports intentionally retain the facade's historical bindings.
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Mapping

from ..claim_guard import GuardedEvidence, guard_evidence
from ..current_evidence import is_admitted_implementation
from ..evidence import EvidenceBundle
from ..evidence_policy import IMPLEMENTED_STATUSES as _IMPLEMENTED_STATUSES
from ..evidence_policy import is_direct_implementation as _has_current_implementation
from ..evidence_policy import record_text as _record_text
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
    MaturityScore,
    Severity,
    TargetLevel,
)
from ..trust_audit import AssumptionCategory, TrustAssumptionAuditor
from ._operations_catalog import OPERATIONS_CHECKLIST
from ._operations_types import PARENT_BY_TARGET as _PARENT_BY_TARGET
from ._operations_types import (
    AssessmentScope,
    OperationsChecklistItem,
    OperationsDomainDraft,
    OperationsEvaluation,
    OperationsGroup,
    OperationsScopeStrength,
    gate_id,
)

# Preserve the historical wildcard imports of this module.
__all__ = [
    "OPERATIONS_CHECKLIST", "AssessmentScope", "AssumptionCategory", "CapabilityDomain",
    "ClosedStrEnum", "Enum", "EvidenceBundle", "EvidenceKind", "EvidenceRecord",
    "EvidenceStatus", "GapCategory", "GapEntry", "GuardedEvidence", "Iterable",
    "Mapping", "MaturityScore", "ObservabilitySecurityReliabilityEvaluator",
    "OperationsChecklistItem", "OperationsDomainDraft", "OperationsEvaluation",
    "OperationsGroup", "OperationsScopeStrength", "ReferenceId", "Severity", "StableId",
    "TargetLevel", "TrustAssumptionAuditor", "annotations", "dataclass",
    "evaluate_observability_security_reliability", "gate_id", "guard_evidence",
    "is_admitted_implementation", "reference", "stable_id",
]


# The trust-assumption categories (Requirement 9.5) recognised by the Task 4.4
# auditor. Safety exclusions (6.6) are audited elsewhere and are not surfaced by
# this operations evaluator.
_TRUST_ASSUMPTION_CATEGORIES: frozenset[AssumptionCategory] = frozenset(
    {
        AssumptionCategory.TRUSTED_TOOL,
        AssumptionCategory.COOPERATIVE_DESCENDANT,
        AssumptionCategory.CALLER_CONTROLLED_DIRECTORY,
        AssumptionCategory.HOST_SECURITY_SERVICE,
    }
)


def _contains(text: str, markers: Iterable[str]) -> bool:
    return any(marker in text for marker in markers)


class ObservabilitySecurityReliabilityEvaluator:
    """Evaluate Requirement 9.1-9.5 observability, security, and reliability gaps."""

    def __init__(self) -> None:
        self._trust_auditor = TrustAssumptionAuditor()

    def evaluate(
        self,
        bundle: EvidenceBundle,
        guarded: GuardedEvidence | None = None,
    ) -> OperationsEvaluation:
        if not isinstance(bundle, EvidenceBundle):
            raise TypeError("bundle must be an EvidenceBundle")
        if guarded is None:
            guarded = guard_evidence(bundle)
        if not isinstance(guarded, GuardedEvidence):
            raise TypeError("guarded must be a GuardedEvidence")

        records = bundle.records
        # The Claim Guard tells us which claims may be asserted in the present
        # tense and which cannot raise OS-substrate maturity (Property 9).
        present_permitted = {
            str(claim.evidence_id): claim.present_tense_permitted
            for claim in guarded.claims
        }
        substrate_blocked = {
            str(claim.evidence_id): claim.substrate_promotion_blocked
            for claim in guarded.claims
        }

        # Requirement 9.5: reuse the Task 4.4 auditor to find every record that
        # implies a trust assumption, so we can surface the disclosed assumption
        # onto the affected gaps as a limitation.
        trust_report = self._trust_auditor.audit(records)
        trust_by_record: dict[str, tuple[AssumptionCategory, ...]] = {}
        for audit in trust_report.audits:
            trust = tuple(
                category
                for category in audit.detected
                if category in _TRUST_ASSUMPTION_CATEGORIES
            )
            if trust:
                trust_by_record[str(audit.evidence_id)] = trust

        os_substrate_strength = self._os_substrate_strength(
            records, present_permitted, substrate_blocked
        )

        drafts: list[OperationsDomainDraft] = []
        gaps: list[GapEntry] = []
        for item in OPERATIONS_CHECKLIST:
            matched = tuple(
                record
                for record in records
                if _contains(_record_text(record), item.markers)
            )
            draft, gap = self._assess_item(
                item,
                matched,
                present_permitted,
                substrate_blocked,
                trust_by_record,
            )
            drafts.append(draft)
            if gap is not None:
                gaps.append(gap)

        return OperationsEvaluation(
            domain_drafts=tuple(drafts),
            gaps=tuple(gaps),
            os_substrate_strength=os_substrate_strength,
        )

    def _os_substrate_strength(
        self,
        records: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
        substrate_blocked: Mapping[str, bool],
    ) -> OperationsScopeStrength:
        """Classify the strongest OS-substrate operations evidence once.

        Hosted / scoped-release operations evidence can never be an OS-substrate
        implementation (Requirement 9.2 / Property 9).
        """

        os_markers = tuple(
            marker
            for item in OPERATIONS_CHECKLIST
            if item.scope is AssessmentScope.OS_SUBSTRATE
            for marker in item.markers
        )
        has_os_substrate = False
        has_hosted = False
        for record in records:
            text = _record_text(record)
            if not _contains(text, os_markers):
                continue
            if self._is_os_substrate_impl(record, present_permitted, substrate_blocked):
                has_os_substrate = True
            elif record.status in _IMPLEMENTED_STATUSES and substrate_blocked.get(
                str(record.id), True
            ):
                # Hosted / scoped-release evidence touching an OS-substrate topic
                # cannot satisfy the OS capability.
                has_hosted = True
        if has_os_substrate:
            return OperationsScopeStrength.OS_SUBSTRATE
        if has_hosted:
            return OperationsScopeStrength.COMPILER_HOSTED_ONLY
        return OperationsScopeStrength.ABSENT

    @staticmethod
    def _is_os_substrate_impl(
        record: EvidenceRecord,
        present_permitted: Mapping[str, bool],
        substrate_blocked: Mapping[str, bool],
    ) -> bool:
        """Return whether a record is a genuine OS-substrate implementation."""

        record_id = str(record.id)
        return (
            _has_current_implementation(record)
            and present_permitted.get(record_id, False)
            and not substrate_blocked.get(record_id, True)
        )

    def _assess_item(
        self,
        item: OperationsChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
        substrate_blocked: Mapping[str, bool],
        trust_by_record: Mapping[str, tuple[AssumptionCategory, ...]],
    ) -> tuple[OperationsDomainDraft, GapEntry | None]:
        observed_status = _strongest_status(matched)
        supporting_ids = tuple(reference(record.id) for record in matched)

        if item.scope is AssessmentScope.COMPILER_HOSTED:
            # Hosted/scoped status is acceptable only for evidence explicitly
            # admitted to this capability and target.
            satisfied = any(
                is_admitted_implementation(
                    record, str(item.capability_id), item.target_level
                )
                and present_permitted.get(str(record.id), False)
                for record in matched
            )
        else:
            # OS-substrate capabilities additionally require a non-hosted direct
            # implementation; hosted/scoped evidence can never satisfy them.
            satisfied = any(
                self._is_os_substrate_impl(
                    record, present_permitted, substrate_blocked
                )
                and is_admitted_implementation(
                    record, str(item.capability_id), item.target_level
                )
                for record in matched
            )

        maturity = (
            MaturityScore.NARROW_EXPERIMENT if satisfied else MaturityScore.ABSENT
        )
        limitations = self._limitations(item, matched, trust_by_record)

        gap: GapEntry | None = None
        gap_ids: tuple[ReferenceId, ...] = ()
        if not satisfied:
            gap = self._build_gap(
                item, matched, observed_status, limitations, substrate_blocked
            )
            gap_ids = (reference(gap.id),)

        domain = CapabilityDomain(
            id=item.capability_id,
            name=item.name,
            target_level=item.target_level,
            description=(
                f"Requirement {', '.join(item.requirement_refs)} {item.group.value} "
                f"capability ({item.scope.value} scope), assessed by the "
                "debugging/observability/security/reliability evaluator."
            ),
            mandatory_for_target=True,
            parent_id=reference(_PARENT_BY_TARGET[item.target_level]),
            evidence_ids=supporting_ids,
            gap_ids=gap_ids,
            dependency_gate_ids=(reference(gate_id(item.group)),),
        )

        draft = OperationsDomainDraft(
            domain=domain,
            group=item.group,
            scope=item.scope,
            observed_status=observed_status,
            maturity_score=maturity,
            supporting_evidence_ids=supporting_ids,
            limitations=limitations,
            satisfied=satisfied,
            gap_id=reference(gap.id) if gap is not None else None,
        )
        return draft, gap

    def _build_gap(
        self,
        item: OperationsChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        observed_status: EvidenceStatus,
        limitations: tuple[str, ...],
        substrate_blocked: Mapping[str, bool],
    ) -> GapEntry:
        primary = item.unsatisfied_category
        secondary: list[GapCategory] = []
        hosted_implemented = item.scope is AssessmentScope.OS_SUBSTRATE and any(
            _has_current_implementation(record)
            and substrate_blocked.get(str(record.id), True)
            for record in matched
        )
        if primary is not GapCategory.VERIFICATION and hosted_implemented:
            secondary.append(GapCategory.VERIFICATION)

        observed_fact, recommendation = self._narrative(
            item, matched, hosted_implemented
        )
        acceptance = tuple(item.acceptance_evidence)
        if limitations:
            acceptance = acceptance + (
                "Disclosed limitations must remain recorded: " + "; ".join(limitations),
            )

        return GapEntry(
            id=stable_id("gap", "operations", str(item.capability_id)),
            title=f"{item.name} gap",
            primary_category=primary,
            secondary_categories=tuple(secondary),
            domain_ids=(reference(item.capability_id),),
            current_status=observed_status,
            target_level=item.target_level,
            severity=self._severity(item),
            dependencies=(reference(gate_id(item.group)),),
            acceptance_evidence=acceptance,
            recommended_owner_area=item.owner_area,
            dependency_criticality=self._dependency_criticality(item),
            safety_impact=self._safety_impact(item),
            claim_risk=1 if hosted_implemented else 0,
            target_unblock_value=self._dependency_criticality(item),
            observed_fact=observed_fact,
            recommendation=recommendation,
        )

    @staticmethod
    def _narrative(
        item: OperationsChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        hosted_implemented: bool,
    ) -> tuple[str, str]:
        source = item.authoritative_paths[0]
        if item.scope is AssessmentScope.COMPILER_HOSTED:
            observed = (
                f"{item.name}: no direct current implementation evidence for this "
                f"hosted tooling capability (authoritative source {source})."
            )
            recommendation = (
                f"Provide direct current implementation evidence for {item.name} in "
                "the hosted toolchain/service scope."
            )
            return observed, recommendation
        if hosted_implemented:
            boundary_note = (
                "only compiler / hosted-service operations evidence exists, which "
                "cannot satisfy this OS-substrate capability"
            )
        else:
            boundary_note = "no OS-substrate implementation evidence exists"
        observed = f"{item.name}: {boundary_note} (authoritative source {source})."
        recommendation = (
            f"Implement {item.name} in a Nebula-owned OS substrate; compiler or "
            "hosted-service operations evidence cannot raise this capability's maturity."
        )
        return observed, recommendation

    def _limitations(
        self,
        item: OperationsChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        trust_by_record: Mapping[str, tuple[AssumptionCategory, ...]],
    ) -> tuple[str, ...]:
        limitations: set[str] = set(item.non_claims)
        for record in matched:
            if str(record.id) not in trust_by_record:
                continue
            for text in (*record.limitations, *record.trust_assumptions):
                if text.strip():
                    limitations.add(text)
        return tuple(sorted(limitations))

    @staticmethod
    def _severity(item: OperationsChecklistItem) -> Severity:
        if item.scope is AssessmentScope.COMPILER_HOSTED:
            return Severity.MEDIUM
        if item.group is OperationsGroup.SECURITY:
            return Severity.HIGH
        return Severity.MEDIUM

    @staticmethod
    def _dependency_criticality(item: OperationsChecklistItem) -> int:
        if item.scope is AssessmentScope.COMPILER_HOSTED:
            return 1
        if item.group is OperationsGroup.SECURITY:
            return 3
        return 2

    @staticmethod
    def _safety_impact(item: OperationsChecklistItem) -> int:
        if item.group is OperationsGroup.SECURITY:
            return 3
        if item.group is OperationsGroup.RELIABILITY:
            return 2
        return 1


def evaluate_observability_security_reliability(
    bundle: EvidenceBundle,
    guarded: GuardedEvidence | None = None,
) -> OperationsEvaluation:
    """Convenience API for the operations evaluator."""

    return ObservabilitySecurityReliabilityEvaluator().evaluate(bundle, guarded)
