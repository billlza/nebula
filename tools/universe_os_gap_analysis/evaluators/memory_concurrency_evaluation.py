"""Memory/concurrency/safety evaluation orchestration and result construction."""

from __future__ import annotations

from collections.abc import Mapping

from ..claim_guard import GuardedEvidence, guard_evidence
from ..evidence import EvidenceBundle
from ..evidence_policy import IMPLEMENTED_STATUSES as _IMPLEMENTED_STATUSES
from ..evidence_policy import strongest_status as _strongest_status
from ..identifiers import reference, stable_id
from ..models import (
    CapabilityDomain,
    EvidenceRecord,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    Severity,
    TargetLevel,
)
from ..public_api_compat import bind_public_function, bind_public_type
from .memory_concurrency_catalog import MEMORY_SAFETY_CHECKLIST
from .memory_concurrency_matching import (
    concurrency_model_strength as _concurrency_model_strength,
)
from .memory_concurrency_matching import current_or_specified as _current_or_specified
from .memory_concurrency_matching import exclusion_limitations as _exclusion_limitations
from .memory_concurrency_matching import is_satisfied as _is_satisfied
from .memory_concurrency_matching import matching_records as _matching_records
from .memory_concurrency_matching import safety_model_strength as _safety_model_strength
from .memory_concurrency_specs import (
    CONCURRENCY_CAPABILITY_ID,
    HARDWARE_LOWLEVEL_CAPABILITY_ID,
    OWNERSHIP_CAPABILITY_ID,
    UNSAFE_FFI_CAPABILITY_ID,
)
from .memory_concurrency_types import (
    _PUBLIC_MODULE,
    CapabilityKind,
    ConcurrencyModelStrength,
    MemorySafetyChecklistItem,
    MemorySafetyDomainDraft,
    MemorySafetyEvaluation,
    SafetyModelStrength,
)


class MemoryConcurrencySafetyEvaluator:
    """Evaluate Requirement 6 memory, ownership, concurrency, and safety gaps."""

    def evaluate(
        self,
        bundle: EvidenceBundle,
        guarded: GuardedEvidence | None = None,
    ) -> MemorySafetyEvaluation:
        if not isinstance(bundle, EvidenceBundle):
            raise TypeError("bundle must be an EvidenceBundle")
        if guarded is None:
            guarded = guard_evidence(bundle)
        if not isinstance(guarded, GuardedEvidence):
            raise TypeError("guarded must be a GuardedEvidence")

        records = bundle.records
        present_permitted = {
            str(claim.evidence_id): claim.present_tense_permitted
            for claim in guarded.claims
        }
        safety_strength = self._safety_model_strength(records, present_permitted)
        concurrency_strength = self._concurrency_model_strength(
            records, present_permitted
        )

        drafts: list[MemorySafetyDomainDraft] = []
        gaps: list[GapEntry] = []
        for item in MEMORY_SAFETY_CHECKLIST:
            matched = _matching_records(records, item)
            draft, gap = self._assess_item(
                item,
                matched,
                present_permitted,
                safety_strength,
                concurrency_strength,
            )
            drafts.append(draft)
            if gap is not None:
                gaps.append(gap)

        return MemorySafetyEvaluation(
            domain_drafts=tuple(drafts),
            gaps=tuple(gaps),
            safety_model_strength=safety_strength,
            concurrency_model_strength=concurrency_strength,
        )

    @staticmethod
    def _safety_model_strength(
        records: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
    ) -> SafetyModelStrength:
        return _safety_model_strength(records, present_permitted)

    @staticmethod
    def _concurrency_model_strength(
        records: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
    ) -> ConcurrencyModelStrength:
        return _concurrency_model_strength(records, present_permitted)

    @staticmethod
    def _current_or_specified(
        record: EvidenceRecord,
        present_permitted: Mapping[str, bool],
        capability_id: str,
        target_level: TargetLevel,
    ) -> bool:
        return _current_or_specified(
            record, present_permitted, capability_id, target_level
        )

    def _assess_item(
        self,
        item: MemorySafetyChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
        safety_strength: SafetyModelStrength,
        concurrency_strength: ConcurrencyModelStrength,
    ) -> tuple[MemorySafetyDomainDraft, GapEntry | None]:
        observed_status = _strongest_status(matched)
        supporting_ids = tuple(reference(record.id) for record in matched)
        exclusion_limitations = self._exclusion_limitations(matched)

        satisfied, safety_flag, concurrency_flag = self._is_satisfied(
            item,
            matched,
            present_permitted,
            safety_strength,
            concurrency_strength,
        )
        domain = CapabilityDomain(
            id=item.capability_id,
            name=item.name,
            target_level=item.target_level,
            description=(
                f"Requirement {', '.join(item.requirement_refs)} capability assessed by "
                "the memory/ownership/concurrency/unsafe evaluator."
            ),
            mandatory_for_target=True,
            parent_id=reference(item.parent_capability_id),
            evidence_ids=supporting_ids,
        )

        gap: GapEntry | None = None
        if not satisfied:
            gap = self._build_gap(
                item,
                matched,
                observed_status,
                exclusion_limitations,
                concurrency_strength,
            )
            domain = CapabilityDomain(
                id=domain.id,
                name=domain.name,
                target_level=domain.target_level,
                description=domain.description,
                mandatory_for_target=domain.mandatory_for_target,
                parent_id=reference(item.parent_capability_id),
                evidence_ids=supporting_ids,
                gap_ids=(reference(gap.id),),
            )

        draft = MemorySafetyDomainDraft(
            domain=domain,
            observed_status=observed_status,
            supporting_evidence_ids=supporting_ids,
            limitations=tuple(sorted(set(item.non_claims) | set(exclusion_limitations))),
            satisfied=satisfied,
            gap_id=reference(gap.id) if gap is not None else None,
            safety_model_strength=safety_flag,
            concurrency_model_strength=concurrency_flag,
        )
        return draft, gap

    @staticmethod
    def _is_satisfied(
        item: MemorySafetyChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
        safety_strength: SafetyModelStrength,
        concurrency_strength: ConcurrencyModelStrength,
    ) -> tuple[bool, SafetyModelStrength | None, ConcurrencyModelStrength | None]:
        return _is_satisfied(
            item,
            matched,
            present_permitted,
            safety_strength,
            concurrency_strength,
        )

    @staticmethod
    def _exclusion_limitations(
        matched: tuple[EvidenceRecord, ...],
    ) -> tuple[str, ...]:
        return _exclusion_limitations(matched)

    def _build_gap(
        self,
        item: MemorySafetyChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        observed_status: EvidenceStatus,
        exclusion_limitations: tuple[str, ...],
        concurrency_strength: ConcurrencyModelStrength,
    ) -> GapEntry:
        primary = item.unsatisfied_category
        secondary: list[GapCategory] = []
        if primary is not GapCategory.VERIFICATION and observed_status in _IMPLEMENTED_STATUSES:
            secondary.append(GapCategory.VERIFICATION)

        observed_fact, recommendation = self._narrative(
            item, observed_status, concurrency_strength
        )
        acceptance = tuple(item.acceptance_evidence)
        if exclusion_limitations:
            acceptance = acceptance + (
                "Disclosed exclusions must remain recorded: "
                + "; ".join(exclusion_limitations),
            )

        return GapEntry(
            id=stable_id("gap", "memory-safety", str(item.capability_id)),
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
            dependency_criticality=self._dependency_criticality(item),
            safety_impact=self._safety_impact(item),
            claim_risk=1 if observed_status in _IMPLEMENTED_STATUSES else 0,
            target_unblock_value=self._dependency_criticality(item),
            observed_fact=observed_fact,
            recommendation=recommendation,
        )

    @staticmethod
    def _narrative(
        item: MemorySafetyChecklistItem,
        observed_status: EvidenceStatus,
        concurrency_strength: ConcurrencyModelStrength,
    ) -> tuple[str, str]:
        source = item.authoritative_paths[0]
        if item.capability_id == OWNERSHIP_CAPABILITY_ID:
            observed = (
                "Current evidence provides Rep x Owner inference and conservative "
                "borrow assistance, not a normative move/borrow/lifetime/aliasing "
                f"model (authoritative source {source})."
            )
            recommendation = (
                "Specify and implement a normative move/borrow/lifetime/aliasing "
                "model; borrow assistance cannot satisfy the normative safety capability."
            )
            return observed, recommendation
        if item.kind is CapabilityKind.SCHEDULER_INDEPENDENT:
            if concurrency_strength is ConcurrencyModelStrength.HOSTED_COOPERATIVE_ONLY:
                observed = (
                    "Current async depends on the hosted single-threaded cooperative "
                    f"runtime (authoritative source {source}); no scheduler-independent "
                    "concurrency implementation exists."
                )
            else:
                observed = (
                    "No scheduler-independent concurrency implementation exists "
                    f"(authoritative source {source})."
                )
            recommendation = (
                "Implement scheduler-independent concurrency that does not depend on "
                "the hosted cooperative runtime."
            )
            return observed, recommendation
        observed = (
            "No normative, implemented contract was found for this capability; "
            f"strongest observed evidence status is {observed_status.value} "
            f"(authoritative source {source})."
        )
        recommendation = (
            "Define the normative semantics and provide direct implementation "
            "evidence before relying on this capability for system-level code."
        )
        return observed, recommendation

    @staticmethod
    def _severity(item: MemorySafetyChecklistItem) -> Severity:
        if item.kind is CapabilityKind.SCHEDULER_INDEPENDENT:
            return Severity.HIGH
        if item.capability_id in {
            OWNERSHIP_CAPABILITY_ID,
            UNSAFE_FFI_CAPABILITY_ID,
        }:
            return Severity.HIGH
        return Severity.MEDIUM

    @staticmethod
    def _dependency_criticality(item: MemorySafetyChecklistItem) -> int:
        return (
            3
            if item.target_level is not TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM
            else 2
        )

    @staticmethod
    def _safety_impact(item: MemorySafetyChecklistItem) -> int:
        safety_critical = {
            OWNERSHIP_CAPABILITY_ID,
            UNSAFE_FFI_CAPABILITY_ID,
            CONCURRENCY_CAPABILITY_ID,
            HARDWARE_LOWLEVEL_CAPABILITY_ID,
        }
        return 3 if item.capability_id in safety_critical else 2


def evaluate_memory_concurrency_safety(
    bundle: EvidenceBundle,
    guarded: GuardedEvidence | None = None,
) -> MemorySafetyEvaluation:
    """Convenience API for the memory/ownership/concurrency/unsafe evaluator."""

    return MemoryConcurrencySafetyEvaluator().evaluate(bundle, guarded)


bind_public_type(MemoryConcurrencySafetyEvaluator, _PUBLIC_MODULE)
bind_public_function(evaluate_memory_concurrency_safety, _PUBLIC_MODULE)


__all__ = [
    "MemoryConcurrencySafetyEvaluator",
    "evaluate_memory_concurrency_safety",
]
