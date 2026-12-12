"""Evidence matching and gap construction for Requirement 8 capabilities."""

from __future__ import annotations

from typing import Iterable, Mapping

from ..claim_guard import GuardedEvidence, guard_evidence
from ..current_evidence import is_admitted_implementation
from ..evidence import EvidenceBundle
from ..evidence_policy import record_text as _record_text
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
from .runtime_library_package_catalog import (
    RUNTIME_LIBRARY_PACKAGE_CHECKLIST,
    _FREESTANDING_MARKERS,
    _HOSTED_MARKERS,
    _VERIFICATION_MARKERS,
)
from .runtime_library_package_types import (
    CapabilityKind,
    RuntimeLibraryChecklistItem,
    RuntimeLibraryDomainDraft,
    RuntimeLibraryEvaluation,
    _PUBLIC_MODULE,
)


_CORE_SYSTEM_PREFIXES: tuple[str, ...] = ("core::", "system::")


def classify_core_system_import(
    module_path: str,
    *,
    resolver_support: bool,
    implementation_support: bool,
) -> EvidenceStatus:
    """Classify a ``core::`` or ``system::`` import (Requirement 8.4)."""

    if not isinstance(module_path, str) or not module_path.strip():
        raise ValueError("module_path must be a non-empty string")
    normalized = module_path.strip().lower()
    if not any(normalized.startswith(prefix) for prefix in _CORE_SYSTEM_PREFIXES):
        raise ValueError(
            "classify_core_system_import applies only to core:: or system:: imports"
        )
    for name, value in (
        ("resolver_support", resolver_support),
        ("implementation_support", implementation_support),
    ):
        if not isinstance(value, bool):
            raise TypeError(f"{name} must be a bool")
    if not (resolver_support and implementation_support):
        return EvidenceStatus.PLANNED
    return EvidenceStatus.EXPERIMENTAL


_PREVIEW_STATUSES: frozenset[EvidenceStatus] = frozenset(
    {EvidenceStatus.INSTALLED_PREVIEW, EvidenceStatus.REPO_PREVIEW}
)


def _contains(text: str, markers: Iterable[str]) -> bool:
    return any(marker in text for marker in markers)


class RuntimeLibraryPackageEvaluator:
    """Evaluate Requirement 8 runtime, library-layer, and package-system gaps."""

    def evaluate(
        self,
        bundle: EvidenceBundle,
        guarded: GuardedEvidence | None = None,
    ) -> RuntimeLibraryEvaluation:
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

        drafts: list[RuntimeLibraryDomainDraft] = []
        gaps: list[GapEntry] = []
        preserved: set[EvidenceStatus] = set()
        for item in RUNTIME_LIBRARY_PACKAGE_CHECKLIST:
            matched = tuple(
                record
                for record in records
                if _contains(_record_text(record), item.markers)
            )
            preserved.update(
                record.status
                for record in matched
                if record.status in _PREVIEW_STATUSES
            )
            draft, gap = self._assess_item(item, matched, present_permitted)
            drafts.append(draft)
            if gap is not None:
                gaps.append(gap)

        return RuntimeLibraryEvaluation(
            domain_drafts=tuple(drafts),
            gaps=tuple(gaps),
            preserved_preview_statuses=tuple(preserved),
        )

    def _assess_item(
        self,
        item: RuntimeLibraryChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
    ) -> tuple[RuntimeLibraryDomainDraft, GapEntry | None]:
        observed_status = _strongest_status(matched)
        supporting_ids = tuple(reference(record.id) for record in matched)
        preview_statuses = tuple(
            sorted(
                {
                    record.status
                    for record in matched
                    if record.status in _PREVIEW_STATUSES
                },
                key=lambda status: status.value,
            )
        )
        satisfied = self._is_satisfied(item, matched, present_permitted)

        domain = CapabilityDomain(
            id=item.capability_id,
            name=item.name,
            target_level=item.target_level,
            description=(
                f"Requirement {', '.join(item.requirement_refs)} capability assessed by "
                "the runtime/library/package evaluator."
            ),
            mandatory_for_target=True,
            parent_id=reference(item.parent_capability_id),
            evidence_ids=supporting_ids,
        )

        gap: GapEntry | None = None
        if not satisfied:
            gap = self._build_gap(item, matched, observed_status)
            domain = CapabilityDomain(
                id=domain.id,
                name=domain.name,
                target_level=domain.target_level,
                description=domain.description,
                mandatory_for_target=domain.mandatory_for_target,
                parent_id=item.parent_capability_id,
                evidence_ids=supporting_ids,
                gap_ids=(reference(gap.id),),
            )

        draft = RuntimeLibraryDomainDraft(
            domain=domain,
            observed_status=observed_status,
            supporting_evidence_ids=supporting_ids,
            preview_statuses=preview_statuses,
            limitations=tuple(item.non_claims),
            satisfied=satisfied,
            gap_id=reference(gap.id) if gap is not None else None,
        )
        return draft, gap

    def _is_satisfied(
        self,
        item: RuntimeLibraryChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
    ) -> bool:
        if item.kind is CapabilityKind.ASSESSMENT:
            return any(
                _contains(_record_text(record), _VERIFICATION_MARKERS)
                and is_admitted_implementation(
                    record, str(item.capability_id), item.target_level
                )
                and present_permitted.get(str(record.id), False)
                for record in matched
            )
        if item.kind is CapabilityKind.HOSTED_PRESENT:
            return any(
                is_admitted_implementation(
                    record, str(item.capability_id), item.target_level
                )
                and present_permitted.get(str(record.id), False)
                and _contains(_record_text(record), _HOSTED_MARKERS)
                for record in matched
            )
        if item.kind in (
            CapabilityKind.FREESTANDING_IMPL,
            CapabilityKind.FUTURE_LAYER,
        ):
            return any(
                is_admitted_implementation(
                    record, str(item.capability_id), item.target_level
                )
                and present_permitted.get(str(record.id), False)
                and _contains(_record_text(record), _FREESTANDING_MARKERS)
                for record in matched
            )
        return any(
            is_admitted_implementation(
                record, str(item.capability_id), item.target_level
            )
            and present_permitted.get(str(record.id), False)
            for record in matched
        )

    def _build_gap(
        self,
        item: RuntimeLibraryChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        observed_status: EvidenceStatus,
    ) -> GapEntry:
        if item.kind is CapabilityKind.FUTURE_LAYER and observed_status in (
            EvidenceStatus.UNKNOWN,
            EvidenceStatus.PLANNED,
        ):
            current_status = EvidenceStatus.PLANNED
        else:
            current_status = observed_status

        limitations: set[str] = set(item.non_claims)
        for record in matched:
            limitations.update(record.limitations)
        acceptance = (
            tuple(sorted(set(item.acceptance_evidence) | limitations))
            or item.acceptance_evidence
        )

        severity = (
            Severity.HIGH
            if item.target_level is TargetLevel.T2_FREESTANDING_SUBSTRATE
            else Severity.MEDIUM
        )
        dependency_criticality = (
            2 if item.target_level is TargetLevel.T2_FREESTANDING_SUBSTRATE else 1
        )
        matched_note = (
            f" (matched evidence: {', '.join(sorted(str(record.id) for record in matched))})"
            if matched
            else " (no matching evidence found)"
        )
        return GapEntry(
            id=stable_id("gap", "runtime-library-package", str(item.capability_id)),
            title=f"Runtime/library/package gap: {item.name}",
            primary_category=item.unsatisfied_category,
            secondary_categories=(),
            domain_ids=(reference(item.capability_id),),
            current_status=current_status,
            target_level=item.target_level,
            severity=severity,
            dependencies=(),
            acceptance_evidence=acceptance,
            recommended_owner_area=item.owner_area,
            dependency_criticality=dependency_criticality,
            safety_impact=0,
            claim_risk=1,
            target_unblock_value=dependency_criticality,
            observed_fact=(
                f"{item.name} has no accepted current implementation satisfying "
                f"Requirement {', '.join(item.requirement_refs)}; strongest observed "
                f"status is {observed_status.value}{matched_note}."
            ),
            recommendation=(
                f"Implement and verify {item.name} before depending on it for "
                "freestanding or ecosystem work."
            ),
        )


def evaluate_runtime_library_package(
    bundle: EvidenceBundle,
    guarded: GuardedEvidence | None = None,
) -> RuntimeLibraryEvaluation:
    """Convenience API for the runtime/library/package evaluator (Task 6.2)."""

    return RuntimeLibraryPackageEvaluator().evaluate(bundle, guarded)


bind_public_type(RuntimeLibraryPackageEvaluator, _PUBLIC_MODULE)
bind_public_function(classify_core_system_import, _PUBLIC_MODULE)
bind_public_function(evaluate_runtime_library_package, _PUBLIC_MODULE)


__all__ = [
    "RuntimeLibraryPackageEvaluator",
    "classify_core_system_import",
    "evaluate_runtime_library_package",
]
