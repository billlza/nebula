"""FFI/ABI, compilation, linking, and backend evaluator (Requirement 7.1-7.6).

The compatibility facade in this module retains the established public API.
Immutable values, the closed matching specification, the checklist catalog,
result values, and matching rules live in focused sibling modules. Evaluation
continues to keep hosted ABI evidence separate from freestanding ABI domains,
blocks backend-independence claims backed by generated C++ or external clang,
and applies the scoped, validated primitive-object wording bound.
"""

from __future__ import annotations

# These imports intentionally preserve the module's established public names.
# Consumers should prefer the ABI-specific exports listed at the bottom.
import typing as _typing
from dataclasses import dataclass
from enum import Enum

from ..claim_guard import (
    PRIMITIVE_OBJECT_FORBIDDEN_TERMS,
    PRIMITIVE_OBJECT_SCOPE_NOTE,
    PRIMITIVE_OBJECT_WORDING,
    GuardedEvidence,
    guard_evidence,
)
from ..current_evidence import is_admitted_implementation, record_applies_to_capability
from ..evidence import EvidenceBundle
from ..evidence_policy import IMPLEMENTED_STATUSES as _IMPLEMENTED_STATUSES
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
    Severity,
    TargetLevel,
    VerificationState,
)
from .abi_backend_catalog import ABI_BACKEND_CHECKLIST
from .abi_backend_matching import assess_primitive_object as _assess_primitive_object
from .abi_backend_matching import assess_t1_independence as _assess_t1_independence
from .abi_backend_matching import record_satisfies as _record_satisfies
from .abi_backend_results import (
    AbiBackendDomainDraft,
    AbiBackendEvaluation,
    PrimitiveObjectFinding,
    T1IndependenceAssessment,
)
from .abi_backend_types import (
    AbiBackendCapabilityKind,
    AbiBackendChecklistItem,
    AbiScope,
)

# These aliases are part of the historical typing and wildcard exports.
Iterable = _typing.Iterable
Mapping = _typing.Mapping


class AbiBackendEvaluator:
    """Evaluate Requirement 7.1-7.6 FFI/ABI, compilation, linking, and backend gaps."""

    def evaluate(
        self,
        bundle: EvidenceBundle,
        guarded: GuardedEvidence | None = None,
    ) -> AbiBackendEvaluation:
        if not isinstance(bundle, EvidenceBundle):
            raise TypeError("bundle must be an EvidenceBundle")
        if guarded is None:
            guarded = guard_evidence(bundle)
        if not isinstance(guarded, GuardedEvidence):
            raise TypeError("guarded must be a GuardedEvidence")

        records = bundle.records
        present_permitted = {
            str(claim.evidence_id): claim.present_tense_permitted for claim in guarded.claims
        }

        drafts: list[AbiBackendDomainDraft] = []
        gaps: list[GapEntry] = []
        for item, matched in bundle.match_checklist(ABI_BACKEND_CHECKLIST):
            draft, gap = self._assess_item(item, matched, present_permitted)
            drafts.append(draft)
            if gap is not None:
                gaps.append(gap)

        t1 = self._assess_t1_independence(records, present_permitted)
        primitive = self._assess_primitive_object(records)
        if not t1.achieved:
            gaps.append(self._build_t1_gap(t1))

        return AbiBackendEvaluation(
            domain_drafts=tuple(drafts),
            gaps=tuple(gaps),
            t1_independence=t1,
            primitive_object=primitive,
        )

    def _assess_item(
        self,
        item: AbiBackendChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
    ) -> tuple[AbiBackendDomainDraft, GapEntry | None]:
        observed_status = _strongest_status(matched)
        supporting_ids = tuple(reference(record.id) for record in matched)
        satisfied = any(
            self._record_satisfies(item, record, present_permitted) for record in matched
        )

        gap: GapEntry | None = None
        if not satisfied:
            gap = self._build_gap(item, observed_status)

        domain = CapabilityDomain(
            id=item.capability_id,
            name=item.name,
            target_level=item.target_level,
            description=(
                f"Requirement {', '.join(item.requirement_refs)} capability assessed by "
                "the ABI/backend evaluator."
            ),
            mandatory_for_target=True,
            parent_id=reference(item.parent_capability_id),
            evidence_ids=supporting_ids,
            gap_ids=(reference(gap.id),) if gap is not None else (),
        )
        draft = AbiBackendDomainDraft(
            domain=domain,
            scope=item.scope,
            observed_status=observed_status,
            supporting_evidence_ids=supporting_ids,
            limitations=tuple(item.non_claims),
            satisfied=satisfied,
            gap_id=reference(gap.id) if gap is not None else None,
        )
        return draft, gap

    @staticmethod
    def _record_satisfies(
        item: AbiBackendChecklistItem,
        record: EvidenceRecord,
        present_permitted: Mapping[str, bool],
    ) -> bool:
        return _record_satisfies(item, record, present_permitted)

    def _build_gap(
        self, item: AbiBackendChecklistItem, observed_status: EvidenceStatus
    ) -> GapEntry:
        primary = item.unsatisfied_category
        secondary: list[GapCategory] = []
        if primary is not GapCategory.VERIFICATION and observed_status in _IMPLEMENTED_STATUSES:
            secondary.append(GapCategory.VERIFICATION)

        source = item.authoritative_paths[0]
        observed_fact = (
            "No normative, in-scope, independent implementation was found for "
            f"{item.name}; strongest observed evidence status is "
            f"{observed_status.value} (authoritative source {source})."
        )
        recommendation = (
            f"Define and implement {item.name} within its own scope; hosted C ABI, "
            "generated C++, clang-backed, or primitive relocatable-object evidence "
            "cannot satisfy it."
        )
        return GapEntry(
            id=stable_id("gap", "abi-backend", str(item.capability_id)),
            title=f"{item.name} gap",
            primary_category=primary,
            secondary_categories=tuple(secondary),
            domain_ids=(reference(item.capability_id),),
            current_status=observed_status,
            target_level=item.target_level,
            severity=self._severity(item),
            dependencies=(),
            acceptance_evidence=tuple(item.acceptance_evidence),
            recommended_owner_area=item.owner_area,
            dependency_criticality=self._dependency_criticality(item),
            safety_impact=0,
            claim_risk=(
                2
                if item.kind is AbiBackendCapabilityKind.PIPELINE_INDEPENDENCE
                else 1
            ),
            target_unblock_value=self._dependency_criticality(item),
            observed_fact=observed_fact,
            recommendation=recommendation,
        )

    @staticmethod
    def _severity(item: AbiBackendChecklistItem) -> Severity:
        if item.kind in {
            AbiBackendCapabilityKind.ABI_FREESTANDING,
            AbiBackendCapabilityKind.PIPELINE_INDEPENDENCE,
        }:
            return Severity.HIGH
        return Severity.MEDIUM

    @staticmethod
    def _dependency_criticality(item: AbiBackendChecklistItem) -> int:
        return 3 if item.target_level is not TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM else 2

    def _assess_t1_independence(
        self,
        records: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
    ) -> T1IndependenceAssessment:
        return _assess_t1_independence(records, present_permitted)

    @staticmethod
    def _build_t1_gap(t1: T1IndependenceAssessment) -> GapEntry:
        return GapEntry(
            id=stable_id("gap", "abi-backend", "t1-independence"),
            title="T1 independent language platform is unachieved",
            primary_category=GapCategory.IMPLEMENTATION,
            secondary_categories=(),
            domain_ids=(reference(StableId("capability-t1-language-platform")),),
            current_status=EvidenceStatus.EXPERIMENTAL,
            target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
            severity=Severity.CRITICAL,
            dependencies=(),
            acceptance_evidence=(
                ("A complete production compiler dependency inventory and an accepted "
                 "independent backend/bootstrap path with no generated-C++ or "
                 "external-clang production dependency."),
            ),
            recommended_owner_area="Compiler & ABI",
            dependency_criticality=3,
            safety_impact=0,
            claim_risk=3,
            target_unblock_value=3,
            observed_fact=" ".join(t1.blocking_reasons),
            recommendation=(
                "Complete the production dependency inventory and land an accepted "
                "independent backend/bootstrap path before claiming T1 independence."
            ),
        )

    @staticmethod
    def _assess_primitive_object(
        records: tuple[EvidenceRecord, ...],
    ) -> PrimitiveObjectFinding:
        return _assess_primitive_object(records)


def evaluate_abi_backend(
    bundle: EvidenceBundle,
    guarded: GuardedEvidence | None = None,
) -> AbiBackendEvaluation:
    """Convenience API for the ABI/backend evaluator (Requirement 7.1-7.6)."""

    return AbiBackendEvaluator().evaluate(bundle, guarded)


__all__ = [
    "ABI_BACKEND_CHECKLIST",
    "PRIMITIVE_OBJECT_FORBIDDEN_TERMS",
    "PRIMITIVE_OBJECT_SCOPE_NOTE",
    "PRIMITIVE_OBJECT_WORDING",
    "AbiBackendCapabilityKind",
    "AbiBackendChecklistItem",
    "AbiBackendDomainDraft",
    "AbiBackendEvaluation",
    "AbiBackendEvaluator",
    "AbiScope",
    "CapabilityDomain",
    "ClosedStrEnum",
    "Enum",
    "EvidenceBundle",
    "EvidenceKind",
    "EvidenceRecord",
    "EvidenceStatus",
    "GapCategory",
    "GapEntry",
    "GuardedEvidence",
    "Iterable",
    "Mapping",
    "PrimitiveObjectFinding",
    "ReferenceId",
    "Severity",
    "StableId",
    "T1IndependenceAssessment",
    "TargetLevel",
    "VerificationState",
    "dataclass",
    "evaluate_abi_backend",
    "guard_evidence",
    "is_admitted_implementation",
    "record_applies_to_capability",
    "reference",
    "stable_id",
]
