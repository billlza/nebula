"""Evaluation engine for the kernel, hardware, and driver subsystem catalog."""

from __future__ import annotations

from typing import Iterable, Mapping

from ..claim_guard import GuardedEvidence, guard_evidence
from ..current_evidence import is_admitted_implementation
from ..evidence import EvidenceBundle
from ..evidence_policy import (
    record_text as _record_text,
    strongest_status as _strongest_status,
)
from ..identifiers import StableId, reference, stable_id
from ..models import (
    CapabilityDomain,
    EvidenceRecord,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    MaturityScore,
    Severity,
    TargetLevel,
)
from ..public_api_compat import bind_public_function, bind_public_type
from .kernel_hardware_driver_catalog import KERNEL_HARDWARE_DRIVER_CHECKLIST
from .kernel_hardware_driver_types import (
    KernelHardwareDriverEvaluation,
    SubsystemChecklistItem,
    SubsystemDomainDraft,
    _PUBLIC_MODULE,
)

# Parent T3 umbrella capability from catalog.CAPABILITY_DEFINITIONS.
_PARENT_T3 = StableId("capability-t3-kernel-foundation")

def _contains(text: str, markers: Iterable[str]) -> bool:
    return any(marker in text for marker in markers)


class KernelHardwareDriverEvaluator:
    """Evaluate Requirement 10.1-10.3/10.6/12.6 kernel, hardware, and driver gaps."""

    def evaluate(
        self,
        bundle: EvidenceBundle,
        guarded: GuardedEvidence | None = None,
    ) -> KernelHardwareDriverEvaluation:
        if not isinstance(bundle, EvidenceBundle):
            raise TypeError("bundle must be an EvidenceBundle")
        if guarded is None:
            guarded = guard_evidence(bundle)
        if not isinstance(guarded, GuardedEvidence):
            raise TypeError("guarded must be a GuardedEvidence")

        records = bundle.records
        # Claims the guard forbids from present-tense assertion cannot count as a
        # current implementation, even if their status looks implemented.
        present_permitted = {
            str(claim.evidence_id): claim.present_tense_permitted
            for claim in guarded.claims
        }

        drafts: list[SubsystemDomainDraft] = []
        gaps: list[GapEntry] = []
        for item in KERNEL_HARDWARE_DRIVER_CHECKLIST:
            matched = tuple(
                record
                for record in records
                if _contains(_record_text(record), item.markers)
            )
            draft, gap = self._assess_item(item, matched, present_permitted)
            drafts.append(draft)
            gaps.append(gap)

        return KernelHardwareDriverEvaluation(
            domain_drafts=tuple(drafts),
            gaps=tuple(gaps),
        )

    # -- per-subsystem assessment ---------------------------------------- #

    def _assess_item(
        self,
        item: SubsystemChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
    ) -> tuple[SubsystemDomainDraft, GapEntry]:
        observed_status = _strongest_status(matched)
        supporting_ids = tuple(reference(record.id) for record in matched)

        has_impl = any(
            is_admitted_implementation(
                record,
                str(item.capability_id),
                TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
            )
            and present_permitted.get(str(record.id), False)
            for record in matched
        )
        # Requirement 10.6: no direct implementation evidence means score 0.
        raw_score = (
            MaturityScore.NARROW_EXPERIMENT if has_impl else MaturityScore.ABSENT
        )

        gap = self._build_gap(item, matched, observed_status, has_impl)

        domain = CapabilityDomain(
            id=item.capability_id,
            name=item.name,
            target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
            description=(
                f"Requirement {', '.join(item.requirement_refs)} OS-substrate "
                f"subsystem ({item.aspect.value}) assessed independently by the "
                "kernel/hardware/driver evaluator."
            ),
            mandatory_for_target=True,
            parent_id=reference(_PARENT_T3),
            evidence_ids=supporting_ids,
            gap_ids=(reference(gap.id),),
        )

        draft = SubsystemDomainDraft(
            domain=domain,
            aspect=item.aspect,
            has_direct_implementation=has_impl,
            raw_maturity_score=raw_score,
            observed_status=observed_status,
            supporting_evidence_ids=supporting_ids,
            limitations=tuple(sorted(set(item.non_claims))),
            gap_id=reference(gap.id),
        )
        return draft, gap

    @staticmethod
    def _build_gap(
        item: SubsystemChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        observed_status: EvidenceStatus,
        has_impl: bool,
    ) -> GapEntry:
        domain_ref = reference(item.capability_id)
        matched_note = (
            f"matched evidence {', '.join(sorted(str(reference(r.id)) for r in matched))}"
            if matched
            else "no matching evidence"
        )
        if has_impl:
            observed_fact = (
                f"{item.name} has matching direct implementation evidence "
                f"({matched_note}); its maturity is assessed separately and is not "
                "assumed to be complete."
            )
        else:
            observed_fact = (
                f"{item.name} has no direct implementation evidence ({matched_note}); "
                f"per Requirement 10.6 its Maturity_Score is 0 (absent). "
                + " ".join(item.non_claims)
            )
        return GapEntry(
            id=stable_id("gap", "kernel-hardware-driver", str(item.capability_id)),
            title=f"OS-substrate subsystem: {item.name}",
            primary_category=GapCategory.IMPLEMENTATION,
            secondary_categories=(),
            domain_ids=(domain_ref,),
            current_status=observed_status,
            target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
            severity=KernelHardwareDriverEvaluator._severity(item),
            dependencies=(),
            acceptance_evidence=item.acceptance_evidence,
            recommended_owner_area=item.owner_area,
            dependency_criticality=item.dependency_criticality,
            safety_impact=item.safety_impact,
            claim_risk=item.claim_risk,
            target_unblock_value=item.target_unblock_value,
            observed_fact=observed_fact,
            recommendation=(
                f"Register a positive implementation gate for {item.name} and "
                "produce direct implementation evidence before claiming any "
                "maturity; boot or prerequisite gates do not lift this subsystem."
            ),
        )

    @staticmethod
    def _severity(item: SubsystemChecklistItem) -> Severity:
        if item.safety_impact >= 2:
            return Severity.CRITICAL
        if item.safety_impact == 1 or item.dependency_criticality >= 2:
            return Severity.HIGH
        if item.dependency_criticality == 1:
            return Severity.MEDIUM
        return Severity.LOW


def evaluate_kernel_hardware_driver(
    bundle: EvidenceBundle,
    guarded: GuardedEvidence | None = None,
) -> KernelHardwareDriverEvaluation:
    """Evaluate kernel, hardware/firmware, and driver gaps (Requirements 10.1-10.3, 10.6, 12.6)."""

    return KernelHardwareDriverEvaluator().evaluate(bundle, guarded)


# Preserve the facade-qualified serialization contract after moving implementation.
bind_public_type(KernelHardwareDriverEvaluator, _PUBLIC_MODULE)
bind_public_function(evaluate_kernel_hardware_driver, _PUBLIC_MODULE)
