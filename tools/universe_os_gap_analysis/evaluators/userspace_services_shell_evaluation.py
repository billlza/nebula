"""Evaluation policy for userspace, service, and product-shell capabilities."""

from __future__ import annotations

from typing import Iterable, Mapping

from ..claim_guard import GuardedEvidence, guard_evidence
from ..current_evidence import is_admitted_implementation
from ..evidence import EvidenceBundle
from ..evidence_policy import (
    IMPLEMENTED_STATUSES as _IMPLEMENTED_STATUSES,
    record_text as _record_text,
    strongest_status as _strongest_status,
)
from ..identifiers import ReferenceId, StableId, reference, stable_id
from ..models import (
    CapabilityDomain,
    EvidenceRecord,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    MaturityScore,
    Ownership,
    Severity,
    TargetLevel,
)
from ..public_api_compat import bind_public_function, bind_public_type
from .userspace_services_shell_catalog import USERSPACE_CHECKLIST
from .userspace_services_shell_types import (
    CapabilityKind,
    ProcessBoundaryStrength,
    UserspaceChecklistItem,
    UserspaceDomainDraft,
    UserspaceEvaluation,
    UserspaceGateGroup,
    _PUBLIC_MODULE,
    gate_id,
)


_NEBULA_BOUNDARY_MARKERS: tuple[str, ...] = (
    "nebula-owned process",
    "nebula owned process",
    "nebula process supervisor",
    "nebula-owned syscall",
    "nebula owned syscall",
    "process isolation",
    "address-space isolation",
    "address space isolation",
    "syscall boundary",
    "capability-checked handle",
    "user process boundary",
    "process supervisor",
)

_HOST_OWNED_MARKERS: tuple[str, ...] = (
    "host-owned",
    "host owned",
    "hosted control plane",
    "thin-host",
    "thin host",
    "runs on the host os",
    "runs on the host operating system",
    "host owns",
    "hosted service manager",
    "hosted service-manager",
    "hosted example",
    "host os service",
    "host operating system",
)

_PARENT_T4 = StableId("capability-t4-userspace-platform")


def _contains(text: str, markers: Iterable[str]) -> bool:
    return any(marker in text for marker in markers)


def _is_host_owned(record: EvidenceRecord) -> bool:
    if record.scope.ownership is Ownership.HOST_OWNED:
        return True
    return _contains(_record_text(record), _HOST_OWNED_MARKERS)


class UserspaceServicesShellEvaluator:
    """Evaluate Requirement 10.4-10.6 / 12.6 userspace and shell gaps."""

    def evaluate(
        self,
        bundle: EvidenceBundle,
        guarded: GuardedEvidence | None = None,
    ) -> UserspaceEvaluation:
        if not isinstance(bundle, EvidenceBundle):
            raise TypeError("bundle must be an EvidenceBundle")
        if guarded is None:
            guarded = guard_evidence(bundle)
        if not isinstance(guarded, GuardedEvidence):
            raise TypeError("guarded must be a GuardedEvidence")

        records = bundle.records
        # Guard-rejected claims cannot count as current implementations even
        # when their evidence status otherwise appears implemented.
        present_permitted = {
            str(claim.evidence_id): claim.present_tense_permitted
            for claim in guarded.claims
        }
        boundary_strength = self._process_boundary_strength(
            records,
            present_permitted,
        )

        drafts: list[UserspaceDomainDraft] = []
        gaps: list[GapEntry] = []
        for item in USERSPACE_CHECKLIST:
            matched = tuple(
                record
                for record in records
                if _contains(_record_text(record), item.markers)
            )
            draft, gap = self._assess_item(
                item,
                matched,
                present_permitted,
                boundary_strength,
            )
            drafts.append(draft)
            if gap is not None:
                gaps.append(gap)

        return UserspaceEvaluation(
            domain_drafts=tuple(drafts),
            gaps=tuple(gaps),
            process_boundary_strength=boundary_strength,
        )

    def _process_boundary_strength(
        self,
        records: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
    ) -> ProcessBoundaryStrength:
        """Classify the Nebula-owned process/syscall boundary once."""

        has_nebula_owned = False
        has_host_owned = False
        for record in records:
            if _is_host_owned(record):
                has_host_owned = True
                continue
            text = _record_text(record)
            if (
                _contains(text, _NEBULA_BOUNDARY_MARKERS)
                and record.scope.ownership is not Ownership.HOST_OWNED
                and is_admitted_implementation(
                    record,
                    "capability-userspace-process-isolation",
                    TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM,
                )
                and present_permitted.get(str(record.id), False)
            ):
                has_nebula_owned = True
        if has_nebula_owned:
            return ProcessBoundaryStrength.NEBULA_OWNED
        if has_host_owned:
            return ProcessBoundaryStrength.HOST_OWNED_ONLY
        return ProcessBoundaryStrength.ABSENT

    def _assess_item(
        self,
        item: UserspaceChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
        boundary_strength: ProcessBoundaryStrength,
    ) -> tuple[UserspaceDomainDraft, GapEntry | None]:
        observed_status = _strongest_status(matched)
        supporting_ids = tuple(reference(record.id) for record in matched)
        has_direct_impl = any(
            not _is_host_owned(record)
            and is_admitted_implementation(
                record,
                str(item.capability_id),
                item.target_level,
            )
            and present_permitted.get(str(record.id), False)
            for record in matched
        )
        nebula_owned = boundary_strength is ProcessBoundaryStrength.NEBULA_OWNED

        if nebula_owned and has_direct_impl:
            satisfied = True
            maturity = MaturityScore.NARROW_EXPERIMENT
        else:
            satisfied = False
            maturity = MaturityScore.ABSENT

        if item.kind is CapabilityKind.PROCESS_BOUNDARY:
            satisfied = nebula_owned
            maturity = (
                MaturityScore.NARROW_EXPERIMENT
                if nebula_owned
                else MaturityScore.ABSENT
            )

        limitations = self._limitations(item, matched, boundary_strength)
        gap: GapEntry | None = None
        gap_ids: tuple[ReferenceId, ...] = ()
        if not satisfied:
            gap = self._build_gap(
                item,
                matched,
                observed_status,
                boundary_strength,
                limitations,
            )
            gap_ids = (reference(gap.id),)

        domain = CapabilityDomain(
            id=item.capability_id,
            name=item.name,
            target_level=item.target_level,
            description=(
                f"Requirement {', '.join(item.requirement_refs)} T4 userspace capability "
                f"in the {item.gate_group.value} gate group, assessed by the "
                "userspace/system-service/product-shell evaluator."
            ),
            mandatory_for_target=True,
            parent_id=reference(_PARENT_T4),
            evidence_ids=supporting_ids,
            gap_ids=gap_ids,
            dependency_gate_ids=(reference(gate_id(item.gate_group)),),
        )
        draft = UserspaceDomainDraft(
            domain=domain,
            gate_group=item.gate_group,
            observed_status=observed_status,
            maturity_score=maturity,
            supporting_evidence_ids=supporting_ids,
            limitations=limitations,
            satisfied=satisfied,
            nebula_owned=nebula_owned,
            gap_id=reference(gap.id) if gap is not None else None,
        )
        return draft, gap

    def _build_gap(
        self,
        item: UserspaceChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        observed_status: EvidenceStatus,
        boundary_strength: ProcessBoundaryStrength,
        limitations: tuple[str, ...],
    ) -> GapEntry:
        primary = item.unsatisfied_category
        secondary: list[GapCategory] = []
        host_owned_implemented = any(
            _is_host_owned(record) and record.status in _IMPLEMENTED_STATUSES
            for record in matched
        )
        if primary is not GapCategory.VERIFICATION and host_owned_implemented:
            secondary.append(GapCategory.VERIFICATION)

        observed_fact, recommendation = self._narrative(
            item,
            boundary_strength,
            matched,
        )
        acceptance = tuple(item.acceptance_evidence)
        if limitations:
            acceptance += (
                "Disclosed limitations must remain recorded: "
                + "; ".join(limitations),
            )

        return GapEntry(
            id=stable_id("gap", "userspace", str(item.capability_id)),
            title=f"{item.name} gap",
            primary_category=primary,
            secondary_categories=tuple(secondary),
            domain_ids=(reference(item.capability_id),),
            current_status=observed_status,
            target_level=item.target_level,
            severity=self._severity(item),
            dependencies=(reference(gate_id(item.gate_group)),),
            acceptance_evidence=acceptance,
            recommended_owner_area=item.owner_area,
            dependency_criticality=self._dependency_criticality(item),
            safety_impact=self._safety_impact(item),
            claim_risk=1 if host_owned_implemented else 0,
            target_unblock_value=self._dependency_criticality(item),
            observed_fact=observed_fact,
            recommendation=recommendation,
        )

    @staticmethod
    def _narrative(
        item: UserspaceChecklistItem,
        boundary_strength: ProcessBoundaryStrength,
        matched: tuple[EvidenceRecord, ...],
    ) -> tuple[str, str]:
        source = item.authoritative_paths[0]
        if boundary_strength is ProcessBoundaryStrength.HOST_OWNED_ONLY:
            boundary_note = (
                "only host-owned / thin-host adjacency exists (T0), so this T4 "
                "capability stays Maturity_Score 0"
            )
        elif boundary_strength is ProcessBoundaryStrength.NEBULA_OWNED:
            boundary_note = (
                "a Nebula-owned process/syscall boundary exists but this capability "
                "has no direct implementation evidence, so it stays Maturity_Score 0"
            )
        else:
            boundary_note = (
                "no Nebula-owned process/syscall boundary exists, so this T4 "
                "capability stays Maturity_Score 0"
            )
        observed = f"{item.name}: {boundary_note} (authoritative source {source})."
        if item.kind is CapabilityKind.PROCESS_BOUNDARY:
            recommendation = (
                "Establish a Nebula-owned process/syscall boundary with address-space "
                "isolation before any T4 userspace capability can exceed Maturity_Score 0."
            )
        else:
            recommendation = (
                f"Implement {item.name} above a Nebula-owned process/syscall boundary; "
                "host-owned adjacency cannot raise this T4 capability's maturity."
            )
        return observed, recommendation

    def _limitations(
        self,
        item: UserspaceChecklistItem,
        matched: tuple[EvidenceRecord, ...],
        boundary_strength: ProcessBoundaryStrength,
    ) -> tuple[str, ...]:
        limitations: set[str] = set(item.non_claims)
        if boundary_strength is ProcessBoundaryStrength.HOST_OWNED_ONLY:
            limitations.add(
                "Host-owned / thin-host adjacency belongs to T0 and cannot raise "
                "this T4 capability's maturity above 0."
            )
        for record in matched:
            if _is_host_owned(record):
                limitations.update(record.limitations)
        return tuple(sorted(limitations))

    @staticmethod
    def _severity(item: UserspaceChecklistItem) -> Severity:
        if item.kind is CapabilityKind.PROCESS_BOUNDARY:
            return Severity.CRITICAL
        if item.gate_group in {
            UserspaceGateGroup.ISOLATION,
            UserspaceGateGroup.UPDATE_RECOVERY,
        }:
            return Severity.HIGH
        return Severity.MEDIUM

    @staticmethod
    def _dependency_criticality(item: UserspaceChecklistItem) -> int:
        if item.kind is CapabilityKind.PROCESS_BOUNDARY:
            return 4
        if item.gate_group is UserspaceGateGroup.ISOLATION:
            return 3
        return 2

    @staticmethod
    def _safety_impact(item: UserspaceChecklistItem) -> int:
        if item.gate_group is UserspaceGateGroup.ISOLATION:
            return 3
        if item.gate_group is UserspaceGateGroup.UPDATE_RECOVERY:
            return 2
        return 1


def evaluate_userspace_services_shell(
    bundle: EvidenceBundle,
    guarded: GuardedEvidence | None = None,
) -> UserspaceEvaluation:
    """Convenience API for the userspace/system-service/product-shell evaluator."""

    return UserspaceServicesShellEvaluator().evaluate(bundle, guarded)


bind_public_type(UserspaceServicesShellEvaluator, _PUBLIC_MODULE)
bind_public_function(evaluate_userspace_services_shell, _PUBLIC_MODULE)
