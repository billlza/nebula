"""Fan out repository evidence to every domain evaluator exactly once."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

from .claim_guard import GuardedEvidence
from .evaluators.abi_backend import evaluate_abi_backend
from .evaluators.application_ecosystem_release import (
    evaluate_application_ecosystem_release,
)
from .evaluators.boot import evaluate_boot
from .evaluators.kernel_hardware_driver import evaluate_kernel_hardware_driver
from .evaluators.memory_concurrency_safety import evaluate_memory_concurrency_safety
from .evaluators.observability_security_reliability import (
    evaluate_observability_security_reliability,
)
from .evaluators.preview_security_obligations import (
    evaluate_preview_security_obligations,
)
from .evaluators.runtime_library_package import evaluate_runtime_library_package
from .evaluators.userspace_services_shell import evaluate_userspace_services_shell
from .evidence import EvidenceBundle
from .evidence_policy import STATUS_STRENGTH_RANK
from .identifiers import ReferenceId, stable_id
from .language_evaluator import evaluate_language_type_system
from .models import (
    CapabilityDomain,
    EvidenceStatus,
    GapEntry,
    HardGate,
    MaturityScore,
)


@dataclass(frozen=True, slots=True)
class DomainVerdict:
    """One evaluator's authoritative judgement for a capability domain."""

    domain: CapabilityDomain
    observed_status: EvidenceStatus
    supporting_evidence_ids: tuple[ReferenceId, ...]
    limitations: tuple[str, ...]
    satisfied: bool | None
    score_cap: MaturityScore | None


@dataclass(frozen=True, slots=True)
class EvaluationCollection:
    verdicts: tuple[DomainVerdict, ...]
    gaps: tuple[GapEntry, ...]
    evaluator_gates: tuple[HardGate, ...]

    @property
    def domains(self) -> tuple[CapabilityDomain, ...]:
        return tuple(verdict.domain for verdict in self.verdicts)

    def bind_gap_dependencies(
        self, gaps: tuple[GapEntry, ...], domains: tuple[CapabilityDomain, ...]
    ) -> tuple[GapEntry, ...]:
        """Apply the same domain-specific registry bindings used by assessments.

        A local gate may be shared by domains with different registry gates.
        Translate only complete dependency groups declared by the owning
        domains. An unrecognized reference cannot be dropped or inferred.
        """

        local = {item.id: set(item.dependency_gate_ids) for item in self.domains}
        bound = {item.id: item.dependency_gate_ids for item in domains}
        result: list[GapEntry] = []
        for gap in gaps:
            if not gap.dependencies:
                result.append(gap)
                continue
            requested = set(gap.dependencies)
            matched: set[ReferenceId] = set()
            translated: set[ReferenceId] = set()
            for domain_id in gap.domain_ids:
                if domain_id not in local or domain_id not in bound:
                    raise ValueError(f"unknown gap domain {domain_id} for {gap.id}")
                group = local[domain_id]
                if group.isdisjoint(requested):
                    continue
                if not group <= requested or not bound[domain_id]:
                    raise ValueError(f"incomplete gap gate mapping for {gap.id}: {domain_id}")
                matched.update(group)
                translated.update(bound[domain_id])
            if matched != requested:
                raise ValueError(f"unbound gap dependency for {gap.id}")
            result.append(replace(gap, dependencies=tuple(sorted(translated))))
        return tuple(result)


def _status_from_values(statuses: Iterable[EvidenceStatus]) -> EvidenceStatus:
    materialized = tuple(statuses)
    if not materialized:
        return EvidenceStatus.UNKNOWN
    return max(materialized, key=lambda status: STATUS_STRENGTH_RANK[status])


def _dedupe_by_id(items: Iterable[object]) -> tuple:
    seen: set[str] = set()
    ordered: list[object] = []
    for item in items:
        key = str(item.id)  # type: ignore[attr-defined]
        if key not in seen:
            seen.add(key)
            ordered.append(item)
    return tuple(ordered)


def collect_evaluations(
    bundle: EvidenceBundle, guarded: GuardedEvidence
) -> EvaluationCollection:
    """Run every evaluator without discarding its domain-specific verdict."""

    verdicts: list[DomainVerdict] = []
    gaps: list[GapEntry] = []

    def add(
        domain: CapabilityDomain,
        *,
        status: EvidenceStatus,
        evidence_ids: Iterable[ReferenceId],
        limitations: Iterable[str] = (),
        satisfied: bool | None,
        score_cap: MaturityScore | None = None,
    ) -> None:
        verdicts.append(
            DomainVerdict(
                domain=domain,
                observed_status=status,
                supporting_evidence_ids=tuple(evidence_ids),
                limitations=tuple(limitations),
                satisfied=satisfied,
                score_cap=score_cap,
            )
        )

    language = evaluate_language_type_system(bundle, guarded)
    add(
        language.domain,
        status=_status_from_values(f.current_status for f in language.findings),
        evidence_ids=language.domain.evidence_ids,
        satisfied=not language.gaps,
    )
    gaps.extend(language.gaps)

    memory = evaluate_memory_concurrency_safety(bundle, guarded)
    for draft in memory.domain_drafts:
        add(
            draft.domain,
            status=draft.observed_status,
            evidence_ids=draft.supporting_evidence_ids,
            limitations=draft.limitations,
            satisfied=draft.satisfied,
        )
    gaps.extend(memory.gaps)

    abi = evaluate_abi_backend(bundle, guarded)
    for draft in abi.domain_drafts:
        add(
            draft.domain,
            status=draft.observed_status,
            evidence_ids=draft.supporting_evidence_ids,
            limitations=draft.limitations,
            satisfied=draft.satisfied,
        )
    gaps.extend(abi.gaps)

    runtime = evaluate_runtime_library_package(bundle, guarded)
    for draft in runtime.domain_drafts:
        add(
            draft.domain,
            status=draft.observed_status,
            evidence_ids=draft.supporting_evidence_ids,
            limitations=draft.limitations,
            satisfied=draft.satisfied,
        )
    gaps.extend(runtime.gaps)

    boot = evaluate_boot(bundle, guarded)
    boot_assessment_by_domain = {
        str(stable_id("domain", "boot", item.key)): item for item in boot.assessments
    }
    boot_gate_by_id = {str(gate.id): gate for gate in boot.hard_gates}
    for domain in boot.domains:
        assessment = boot_assessment_by_domain[str(domain.id)]
        evaluated_gate = boot_gate_by_id[str(assessment.gate_id)]
        add(
            domain,
            status=assessment.observed_status,
            evidence_ids=assessment.supporting_evidence_ids,
            limitations=evaluated_gate.non_claims,
            satisfied=assessment.satisfied,
            score_cap=assessment.maturity,
        )
    gaps.extend(boot.gaps)

    kernel = evaluate_kernel_hardware_driver(bundle, guarded)
    for draft in kernel.domain_drafts:
        add(
            draft.domain,
            status=draft.observed_status,
            evidence_ids=draft.supporting_evidence_ids,
            limitations=draft.limitations,
            satisfied=draft.has_direct_implementation,
            score_cap=draft.raw_maturity_score,
        )
    gaps.extend(kernel.gaps)

    userspace = evaluate_userspace_services_shell(bundle, guarded)
    for draft in userspace.domain_drafts:
        add(
            draft.domain,
            status=draft.observed_status,
            evidence_ids=draft.supporting_evidence_ids,
            limitations=draft.limitations,
            satisfied=draft.satisfied,
            score_cap=draft.maturity_score,
        )
    gaps.extend(userspace.gaps)

    operations = evaluate_observability_security_reliability(bundle, guarded)
    for draft in operations.domain_drafts:
        add(
            draft.domain,
            status=draft.observed_status,
            evidence_ids=draft.supporting_evidence_ids,
            limitations=draft.limitations,
            satisfied=draft.satisfied,
            score_cap=draft.maturity_score,
        )
    gaps.extend(operations.gaps)

    application = evaluate_application_ecosystem_release(bundle, guarded)
    for draft in application.maturity_drafts():
        add(
            draft.domain,
            status=draft.observed_status,
            evidence_ids=draft.supporting_evidence_ids,
            limitations=draft.limitations,
            satisfied=draft.satisfied,
        )
    gaps.extend(application.gaps)
    gaps.extend(
        evaluate_preview_security_obligations(
            bundle, application, guarded
        ).obligation_gaps
    )

    seen: set[str] = set()
    duplicates: set[str] = set()
    for verdict in verdicts:
        domain_id = str(verdict.domain.id)
        if domain_id in seen:
            duplicates.add(domain_id)
        seen.add(domain_id)
    if duplicates:
        raise ValueError(
            "duplicate evaluator domain verdicts: " + ", ".join(sorted(duplicates))
        )

    return EvaluationCollection(
        verdicts=tuple(sorted(verdicts, key=lambda item: str(item.domain.id))),
        gaps=_dedupe_by_id(gaps),
        evaluator_gates=boot.hard_gates,
    )


__all__ = ["DomainVerdict", "EvaluationCollection", "collect_evaluations"]
