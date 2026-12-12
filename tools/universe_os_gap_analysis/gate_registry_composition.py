"""Canonical Hard-Gate composition from registry definitions and evaluator data."""

from __future__ import annotations

from .current_evidence import CurrentEvidenceResolver
from .evidence import EvidenceBundle
from .gate_registry import CurrentDirectEvidenceBinding, GateDefinition
from .hard_gate_graph import build_hard_gate_graph
from .identifiers import ReferenceId, StableId, reference
from .maturity import compute_direct_evidence_score
from .models import EvidenceStatus, HardGate, MaturityScore


_REGISTRY_STATUS: dict[str, EvidenceStatus] = {
    "planned": EvidenceStatus.PLANNED,
    "experimental": EvidenceStatus.EXPERIMENTAL,
    "candidate": EvidenceStatus.REPO_PREVIEW,
    "accepted": EvidenceStatus.INSTALLED_PREVIEW,
}


def build_registry_hard_gates(
    definitions: tuple[GateDefinition, ...],
    evaluator_gates: tuple[HardGate, ...],
    evidence_bundle: EvidenceBundle,
    current_evidence_bindings: tuple[CurrentDirectEvidenceBinding, ...],
) -> tuple[HardGate, ...]:
    """Build the sole published graph from canonical registry identities.

    Evaluator gates supply evidence and scores only through exact versioned
    aliases.  Every evaluator candidate must be consumed once, so a hidden
    evaluator DAG cannot survive canonical composition.
    """

    evaluator_by_id = {str(gate.id): gate for gate in evaluator_gates}
    if len(evaluator_by_id) != len(evaluator_gates):
        raise ValueError("duplicate evaluator hard-gate candidates")

    bound_ids = [
        evaluator_id
        for definition in definitions
        for evaluator_id in definition.evaluator_gate_ids
    ]
    if len(bound_ids) != len(set(bound_ids)):
        raise ValueError("an evaluator hard-gate candidate is bound more than once")
    missing_bindings = set(bound_ids) - set(evaluator_by_id)
    unbound_candidates = set(evaluator_by_id) - set(bound_ids)
    if missing_bindings or unbound_candidates:
        details: list[str] = []
        if missing_bindings:
            details.append("unknown=" + ",".join(sorted(missing_bindings)))
        if unbound_candidates:
            details.append("unbound=" + ",".join(sorted(unbound_candidates)))
        raise ValueError("registry evaluator_gate_ids mismatch: " + "; ".join(details))

    resolver = CurrentEvidenceResolver(current_evidence_bindings)
    gates: list[HardGate] = []
    for definition in definitions:
        candidates = tuple(
            evaluator_by_id[evaluator_id]
            for evaluator_id in definition.evaluator_gate_ids
        )
        # Registry status classifies the definition; it is never a score proxy.
        evaluator_score = (
            min((candidate.maturity_score for candidate in candidates), key=int)
            if candidates
            else MaturityScore.ABSENT
        )
        bound_records = resolver.records_for_gate(
            definition.gate_id, evidence_bundle.records
        )
        bound_score = compute_direct_evidence_score(bound_records)
        if candidates and evaluator_score is not MaturityScore.ABSENT:
            bound_record_ids = {reference(record.id) for record in bound_records}
            candidate_record_ids = {
                reference(evidence_id)
                for candidate in candidates
                for evidence_id in candidate.evidence_ids
            }
            if bound_score is MaturityScore.ABSENT:
                raise ValueError(
                    "nonzero evaluator gate candidate has no exact current "
                    f"evidence binding: {definition.gate_id}"
                )
            if not bound_record_ids.intersection(candidate_record_ids):
                raise ValueError(
                    "nonzero evaluator gate candidate does not reference its exact "
                    f"bound evidence: {definition.gate_id}"
                )
            score = MaturityScore(
                min(int(evaluator_score), int(bound_score))
            )
        elif candidates:
            score = MaturityScore.ABSENT
        else:
            score = bound_score
        # Canonical gate evidence is support, not context.  Registry/source
        # definitions and evaluator-local contextual references remain in the
        # evidence model, but only exact current-evidence admissions may be
        # attached to a published gate score.
        evidence_ids = {reference(record.id) for record in bound_records}
        blocking_domain_ids: set[ReferenceId] = set()
        for candidate in candidates:
            blocking_domain_ids.update(candidate.blocking_domain_ids)

        gates.append(
            HardGate(
                id=StableId(definition.gate_id),
                title=definition.title,
                target_level=definition.target_level,
                status=_REGISTRY_STATUS[definition.status],
                maturity_score=score,
                dependency_ids=tuple(
                    reference(gate_id) for gate_id in definition.dependency_ids
                ),
                blocking_domain_ids=tuple(sorted(blocking_domain_ids, key=str)),
                evidence_ids=tuple(sorted(evidence_ids, key=str)),
                acceptance_evidence=definition.required_evidence,
                non_claims=(definition.non_claim,),
                owner_area=definition.owner_area,
                parallel_branch=definition.parallel_branch,
                join_gate_ids=tuple(
                    reference(gate_id) for gate_id in definition.join_gate_ids
                ),
            )
        )

    materialized = tuple(sorted(gates, key=lambda gate: str(gate.id)))
    build_hard_gate_graph(materialized)
    return materialized
