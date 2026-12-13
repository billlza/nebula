"""Fail-closed boot evidence assessment and model construction.

This layer consumes the immutable boot specification catalog.  It does not own
catalog data or mutate evidence, and it admits a stage only when current direct
evidence is Validated, exactly scoped, and permitted by Claim Guard.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ..claim_guard import GuardedEvidence, guard_evidence
from ..current_evidence import is_admitted_implementation
from ..evidence import EvidenceBundle
from ..evidence_policy import strongest_status as _strongest_status
from ..identifiers import ReferenceId, StableId, reference, stable_id
from ..models import (
    CapabilityDomain,
    EvidenceRecord,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    HardGate,
    MaturityScore,
    Severity,
    TargetLevel,
)
from ..public_api_compat import bind_public_function, bind_public_type
from .boot_specs import BOOT_CHAIN_SPECS
from .boot_types import (
    _PUBLIC_MODULE,
    BootGateSpec,
    BootStageAssessment,
    BootStageKind,
)


@dataclass(frozen=True, slots=True)
class BootEvaluation:
    """The boot evaluator output: boot-stage domains, gaps, and chain gates."""

    domains: tuple[CapabilityDomain, ...]
    gaps: tuple[GapEntry, ...]
    hard_gates: tuple[HardGate, ...]
    assessments: tuple[BootStageAssessment, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "domains", tuple(sorted(self.domains, key=lambda domain: str(domain.id)))
        )
        object.__setattr__(
            self, "gaps", tuple(sorted(self.gaps, key=lambda gap: str(gap.id)))
        )
        object.__setattr__(
            self,
            "hard_gates",
            tuple(sorted(self.hard_gates, key=lambda gate: str(gate.id))),
        )
        object.__setattr__(
            self,
            "assessments",
            tuple(sorted(self.assessments, key=lambda assessment: assessment.key)),
        )

    def gate_for(self, key: str) -> HardGate | None:
        target = str(stable_id("gate", "boot", key))
        for gate in self.hard_gates:
            if str(gate.id) == target:
                return gate
        return None

    def gap_for(self, key: str) -> GapEntry | None:
        target = str(stable_id("gap", "boot", key))
        for gap in self.gaps:
            if str(gap.id) == target:
                return gap
        return None

    def domain_for(self, key: str) -> CapabilityDomain | None:
        target = str(stable_id("domain", "boot", key))
        for domain in self.domains:
            if str(domain.id) == target:
                return domain
        return None

    def assessment_for(self, key: str) -> BootStageAssessment | None:
        for assessment in self.assessments:
            if assessment.key == key:
                return assessment
        return None

    def dependency_edges(self) -> tuple[tuple[str, str], ...]:
        """Return dependency/dependent key pairs over the candidate chain."""

        edges = (
            (dependency, spec.key)
            for spec in BOOT_CHAIN_SPECS
            for dependency in spec.dependency_keys
        )
        return tuple(sorted(edges))


def _contains(text: str, markers: Iterable[str]) -> bool:
    return any(marker in text for marker in markers)


class BootEvaluator:
    """Evaluate the boot slice and generate pre-kernel Hard-Gate candidates."""

    def evaluate(
        self,
        bundle: EvidenceBundle,
        guarded: GuardedEvidence | None = None,
    ) -> BootEvaluation:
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
        gate_id_by_key = {spec.key: spec.gate_id for spec in BOOT_CHAIN_SPECS}

        assessments: list[BootStageAssessment] = []
        domains: list[CapabilityDomain] = []
        gaps: list[GapEntry] = []
        hard_gates: list[HardGate] = []

        # Primitive object emission can mention a later stage without proving
        # it. Collect both explicit designations and marker hits up front so
        # partial guards and checklist order cannot leak such records into
        # boot-stage status, supporting IDs or satisfaction.
        matches = tuple(bundle.match_checklist(BOOT_CHAIN_SPECS))
        object_ids: set[StableId] = {
            claim.evidence_id for claim in guarded.claims if claim.is_primitive_object
        }
        object_ids.update(
            record.id for spec, records in matches if spec.is_primitive_object for record in records
        )
        for spec, matched in matches:
            if spec.kind is BootStageKind.BOOT_STAGE and object_ids:
                matched = tuple(record for record in matched if record.id not in object_ids)
            assessment = self._assess(spec, matched, present_permitted)
            assessments.append(assessment)

            gap: GapEntry | None = None
            if spec.kind is BootStageKind.BOOT_STAGE and not assessment.satisfied:
                gap = self._build_gap(spec, assessment)
                gaps.append(gap)
            if spec.kind is BootStageKind.BOOT_STAGE:
                domains.append(self._build_domain(spec, assessment, gap))

            hard_gates.append(self._build_gate(spec, assessment, gate_id_by_key))

        return BootEvaluation(
            domains=tuple(domains),
            gaps=tuple(gaps),
            hard_gates=tuple(hard_gates),
            assessments=tuple(assessments),
        )

    def _assess(
        self,
        spec: BootGateSpec,
        matched: tuple[EvidenceRecord, ...],
        present_permitted: Mapping[str, bool],
    ) -> BootStageAssessment:
        supporting_ids = tuple(reference(record.id) for record in matched)

        # Satisfaction requires all fail-closed boundaries: direct current
        # implementation evidence, exact capability/target scope, Validated
        # state, and Claim Guard present-tense permission.
        implemented = tuple(
            record
            for record in matched
            if is_admitted_implementation(
                record, str(spec.domain_id), spec.target_level
            )
            and present_permitted.get(str(record.id), False)
        )
        satisfied = bool(implemented)

        if satisfied:
            observed_status = _strongest_status(implemented)
            maturity = MaturityScore.NARROW_EXPERIMENT
        elif matched:
            observed_status = _strongest_status(matched)
            maturity = MaturityScore.ABSENT
        elif spec.kind is BootStageKind.UPSTREAM_CANDIDATE:
            observed_status = EvidenceStatus.UNKNOWN
            maturity = MaturityScore.ABSENT
        else:
            observed_status = EvidenceStatus.UNSUPPORTED
            maturity = MaturityScore.ABSENT

        return BootStageAssessment(
            key=spec.key,
            gate_id=reference(spec.gate_id),
            kind=spec.kind,
            observed_status=observed_status,
            maturity=maturity,
            supporting_evidence_ids=supporting_ids,
            satisfied=satisfied,
            parallel_branch=spec.parallel_branch,
            is_primitive_object=spec.is_primitive_object,
        )

    def _build_domain(
        self,
        spec: BootGateSpec,
        assessment: BootStageAssessment,
        gap: GapEntry | None,
    ) -> CapabilityDomain:
        assert spec.parent_capability_id is not None
        return CapabilityDomain(
            id=spec.domain_id,
            name=spec.title,
            target_level=spec.target_level,
            description=(
                f"Requirement {', '.join(spec.requirement_refs)} boot-chain stage "
                "assessed by the boot evaluator as a separate piece of evidence and "
                "a separate Hard-Gate candidate."
            ),
            mandatory_for_target=True,
            parent_id=reference(spec.parent_capability_id),
            evidence_ids=assessment.supporting_evidence_ids,
            gap_ids=(reference(gap.id),) if gap is not None else (),
            dependency_gate_ids=(reference(spec.gate_id),),
        )

    def _build_gap(
        self, spec: BootGateSpec, assessment: BootStageAssessment
    ) -> GapEntry:
        is_downstream = spec.target_level is TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION
        dependency_criticality = 3 if is_downstream else 2
        observed = (
            f"{spec.title} has no direct implementation evidence; strongest observed "
            f"status is {assessment.observed_status.value}. It remains a separate, "
            "unmerged pre-kernel Hard-Gate candidate."
        )
        recommendation = (
            f"Implement {spec.title} as an independent gate with direct evidence; "
            "it must not be satisfied by upstream or primitive relocatable-object proofs."
        )
        return GapEntry(
            id=spec.gap_id,
            title=f"{spec.title} gap",
            primary_category=spec.gap_category,
            secondary_categories=(GapCategory.VERIFICATION,),
            domain_ids=(reference(spec.domain_id),),
            current_status=assessment.observed_status,
            target_level=spec.target_level,
            severity=Severity.HIGH,
            dependencies=(),
            acceptance_evidence=spec.acceptance_evidence,
            recommended_owner_area=spec.owner_area,
            dependency_criticality=dependency_criticality,
            safety_impact=1,
            claim_risk=2 if spec.is_join_gate else 1,
            target_unblock_value=dependency_criticality,
            observed_fact=observed,
            recommendation=recommendation,
        )

    def _build_gate(
        self,
        spec: BootGateSpec,
        assessment: BootStageAssessment,
        gate_id_by_key: Mapping[str, StableId],
    ) -> HardGate:
        dependency_ids = tuple(
            reference(gate_id_by_key[dependency])
            for dependency in spec.dependency_keys
        )
        blocking_domain_ids = (
            (reference(spec.domain_id),)
            if spec.kind is BootStageKind.BOOT_STAGE
            else ()
        )

        # Invert the declared join dependencies, including the object input.
        # Referencing a join in this direction never implies satisfaction.
        join_gate_ids: tuple[ReferenceId, ...] = tuple(
            reference(gate_id_by_key[candidate.key])
            for candidate in BOOT_CHAIN_SPECS
            if candidate.is_join_gate and spec.key in candidate.dependency_keys
        )

        return HardGate(
            id=spec.gate_id,
            title=spec.title,
            target_level=spec.target_level,
            status=assessment.observed_status,
            maturity_score=assessment.maturity,
            dependency_ids=dependency_ids,
            blocking_domain_ids=blocking_domain_ids,
            evidence_ids=assessment.supporting_evidence_ids,
            acceptance_evidence=spec.acceptance_evidence,
            non_claims=spec.non_claims,
            owner_area=spec.owner_area,
            parallel_branch=spec.parallel_branch,
            join_gate_ids=join_gate_ids,
        )


def evaluate_boot(
    bundle: EvidenceBundle,
    guarded: GuardedEvidence | None = None,
) -> BootEvaluation:
    """Convenience API for the boot evaluator and pre-kernel gate generation."""

    return BootEvaluator().evaluate(bundle, guarded)


# Preserve historical qualified names for reflection and pickle payloads.  The
# shared module-name object also preserves deterministic protocol-4 pickle bytes.
bind_public_type(BootEvaluation, _PUBLIC_MODULE)
bind_public_type(BootEvaluator, _PUBLIC_MODULE)
bind_public_function(evaluate_boot, _PUBLIC_MODULE)


__all__ = ["BootEvaluation", "BootEvaluator", "evaluate_boot"]
