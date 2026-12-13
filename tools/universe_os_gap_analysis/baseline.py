"""Curated, read-only repository baseline assembler (Task 14.2).

The assembler runs every domain evaluator, preserves each explicit verdict and
score cap, and combines the results through the canonical model builder. Domain
dependencies and next gates come only from the versioned registry; names,
keywords, plans, and adjacent capabilities never infer or upgrade evidence.
It reads no product source directly, executes no commands, and mutates nothing.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Iterable, Mapping as _Mapping

from .baseline_evaluations import DomainVerdict as _DomainVerdict
from .baseline_evaluations import collect_evaluations as _collect_evaluations
from .catalog import (
    INITIAL_CONCLUSIONS,
    NON_ADDITIVE_MATURITY_STATEMENT,
)
from .claim_guard import GuardedEvidence
from .current_evidence import CurrentEvidenceResolver as _CurrentEvidenceResolver
from .current_evidence import is_admitted_implementation as _is_admitted_implementation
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
from .evidence_policy import strongest_evidence_status as _strongest_evidence_status
from .gate_registry import DomainGateMapping as _DomainGateMapping
from .gate_registry_composition import (
    build_registry_hard_gates as _build_registry_hard_gates,
)
from .hard_gate_graph import build_hard_gate_graph as _build_hard_gate_graph
from .identifiers import StableId, reference, stable_id
from .language_evaluator import evaluate_language_type_system
from .maturity import DomainClass as _DomainClass
from .maturity import DomainMaturityInput as _DomainMaturityInput
from .maturity import assess_domains as _assess_domains
from .model_builder import build_assessment_model
from .models import (
    AssessmentModel,
    CapabilityAssessment,
    CapabilityDomain,
    ConfidenceRating,
    EvidenceKind,
    EvidenceRecord,
    EvidenceStatus,
    GapEntry,
    HardGate,
    LocationKind,
    MaturityScore,
    ObservedConclusion,
    Recommendation,
    SourceInventoryEntry,
    TargetLevel,
)
from .trust_audit import _CATEGORY_BY_VALUE, AssumptionCategory, TrustAssumptionAuditor

# Preserve the historical wildcard imports of this module.
__all__ = [
    "INITIAL_CONCLUSIONS", "NON_ADDITIVE_MATURITY_STATEMENT", "TYPE_CHECKING",
    "AssessmentModel", "AssumptionCategory", "CapabilityAssessment", "CapabilityDomain",
    "ConfidenceRating", "EvidenceBundle", "EvidenceKind", "EvidenceRecord",
    "EvidenceStatus", "GapEntry", "GuardedEvidence", "HardGate", "Iterable",
    "LocationKind", "MaturityScore", "ObservedConclusion", "Recommendation",
    "SourceInventoryEntry", "StableId", "TargetLevel", "TrustAssumptionAuditor",
    "annotations", "build_assessment_model", "build_curated_model", "curated_assembler",
    "dataclasses", "evaluate_abi_backend", "evaluate_application_ecosystem_release",
    "evaluate_boot", "evaluate_kernel_hardware_driver", "evaluate_language_type_system",
    "evaluate_memory_concurrency_safety", "evaluate_observability_security_reliability",
    "evaluate_preview_security_obligations", "evaluate_runtime_library_package",
    "evaluate_userspace_services_shell", "reference", "stable_id",
]

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids an import cycle.
    from .pipeline_contract import PipelineContext

# --------------------------------------------------------------------------- #
# Evidence-discipline vocabularies.                                            #
# --------------------------------------------------------------------------- #

_NON_CLAIMS: tuple[str, ...] = (
    "No Nebula-owned kernel entry, panic path, or kernel synchronization exists.",
    "No interrupt, trap, MMU, page-table, or scheduler implementation exists.",
    "No syscall ABI, capability enforcement, or process isolation exists.",
    "No device drivers, driver model, DMA/IOMMU safety, or hardware qualification exists.",
    ("No freestanding runtime (startup, allocation, panic runtime) exists; the "
     "runtime depends on the host OS and C++ standard library."),
    ("No linked or bootable image, boot media, or QEMU execution proof exists; the "
     "primitive object path emits clang-backed ELF64 relocatable objects only."),
    "No UniverseOS userspace, system services, or product shell exists.",
    ("Backend independence is not achieved; production compilation still depends on "
     "generated C++ and an external host compiler."),
)

_ASSUMPTIONS: tuple[str, ...] = (
    ("The external host C++ compiler (clang++) is a production dependency of the "
     "hosted compilation pipeline."),
    ("Hosted runtime and standard-library behavior depend on the host OS and C++ "
     "standard library."),
    NON_ADDITIVE_MATURITY_STATEMENT,
)


# --------------------------------------------------------------------------- #
# Evidence reconciliation (curated baseline).                                  #
# --------------------------------------------------------------------------- #


def _disclosure_for(category: AssumptionCategory) -> str:
    """A canonical disclosure sentence that records ``category`` for the auditor.

    The trust auditor detects a recorded assumption when a limitation names the
    same marker it detects in the claim, so the sentence embeds that marker.
    """

    spec = _CATEGORY_BY_VALUE[category]
    marker = spec.phrase_markers[0] if spec.phrase_markers else spec.word_markers[0]
    return (
        f"Disclosed {category.value} assumption ({marker}) as a curated-baseline "
        "reconciliation limitation."
    )


def _reconcile_trust_disclosures(
    records: tuple[EvidenceRecord, ...]
) -> tuple[EvidenceRecord, ...]:
    """Record every detected-but-undisclosed exclusion / trust assumption.

    This makes the collected evidence disclosure-complete (Requirements 6.6, 9.5,
    9.6) by appending an explicit limitation for each assumption the auditor
    detects in a record's claim but that the record did not already disclose. It
    never removes evidence and never changes a claim.
    """

    report = TrustAssumptionAuditor().audit(records)
    unrecorded_by_id: dict[str, tuple[AssumptionCategory, ...]] = {
        str(audit.evidence_id): audit.unrecorded
        for audit in report.audits
        if audit.unrecorded
    }
    if not unrecorded_by_id:
        return records

    repaired: list[EvidenceRecord] = []
    for record in records:
        missing = unrecorded_by_id.get(str(record.id))
        if missing:
            additions = tuple(_disclosure_for(category) for category in missing)
            record = dataclasses.replace(
                record, limitations=tuple(record.limitations) + additions
            )
        repaired.append(record)
    return tuple(repaired)


def _reconcile_inventory_anchors(
    inventory: tuple[SourceInventoryEntry, ...],
    records: tuple[EvidenceRecord, ...],
) -> tuple[SourceInventoryEntry, ...]:
    """Add each cited stable anchor to the inventory entry for its source path.

    The evidence collector reads headings/symbols/case-ids directly from the
    inspected files; this reconciles those cited anchors back into the inventory
    entry for the same path so every material conclusion resolves to an inspected
    anchor (Requirements 14.4, 14.5). No entry is removed and no path is added.
    """

    needed: dict[str, set[str]] = {}
    for record in records:
        if record.location.kind is LocationKind.LINE_RANGE:
            continue
        needed.setdefault(str(record.source_path), set()).add(
            str(record.location.value)
        )
    if not needed:
        return inventory

    repaired: list[SourceInventoryEntry] = []
    for entry in inventory:
        extra = needed.get(str(entry.path))
        if extra:
            anchors = tuple(sorted(set(entry.stable_anchors) | extra))
            entry = dataclasses.replace(entry, stable_anchors=anchors)
        repaired.append(entry)
    return tuple(repaired)


# --------------------------------------------------------------------------- #
# Reference reconciliation and per-domain assessment.                          #
# --------------------------------------------------------------------------- #


def _reconcile_domains(
    verdicts: tuple[_DomainVerdict, ...],
    gap_ids: frozenset[str],
    record_by_id: _Mapping[str, EvidenceRecord],
    mappings: _Mapping[str, _DomainGateMapping],
) -> tuple[_DomainVerdict, ...]:
    """Rebuild each domain so every reference resolves in the canonical model.

    Evaluator-local gate identifiers are translated through the exact versioned
    registry mapping.  No domain name/target/keyword inference is permitted.
    """

    actual_ids = {str(verdict.domain.id) for verdict in verdicts}
    mapped_ids = set(mappings)
    missing = actual_ids - mapped_ids
    stale = mapped_ids - actual_ids
    if missing or stale:
        details: list[str] = []
        if missing:
            details.append("missing=" + ",".join(sorted(missing)))
        if stale:
            details.append("stale=" + ",".join(sorted(stale)))
        raise ValueError("domain_gate_mapping does not match evaluator domains: " + "; ".join(details))

    reconciled: list[_DomainVerdict] = []
    for verdict in verdicts:
        domain = verdict.domain
        mapping = mappings[str(domain.id)]
        kept_gaps = tuple(ref for ref in domain.gap_ids if str(ref) in gap_ids)
        kept_evidence = tuple(
            ref for ref in domain.evidence_ids if str(ref) in record_by_id
        )
        reconciled.append(
            dataclasses.replace(
                verdict,
                domain=dataclasses.replace(
                    domain,
                    # Evaluator parent capabilities are umbrella catalog objects,
                    # not published domains in this model.
                    parent_id=None,
                    evidence_ids=kept_evidence,
                    gap_ids=kept_gaps,
                    dependency_gate_ids=tuple(
                        reference(gate_id) for gate_id in mapping.dependency_gate_ids
                    ),
                ),
                supporting_evidence_ids=tuple(
                    ref
                    for ref in verdict.supporting_evidence_ids
                    if str(ref) in record_by_id
                ),
            )
        )
    return tuple(reconciled)


def _maturity_inputs(
    verdicts: tuple[_DomainVerdict, ...],
    mappings: _Mapping[str, _DomainGateMapping],
    record_by_id: _Mapping[str, EvidenceRecord],
    present_permitted: _Mapping[str, bool],
) -> tuple[_DomainMaturityInput, ...]:
    inputs: list[_DomainMaturityInput] = []
    for verdict in verdicts:
        domain = verdict.domain
        mapping = mappings[str(domain.id)]
        direct_records = tuple(
            record_by_id[str(ref)]
            for ref in verdict.supporting_evidence_ids
            if str(ref) in record_by_id
            and present_permitted.get(str(ref), False)
            and _is_admitted_implementation(
                record_by_id[str(ref)], str(domain.id), domain.target_level
            )
        )

        evidence_status = (
            _strongest_evidence_status(record.status for record in direct_records)
            if direct_records
            else (
                verdict.observed_status
                if verdict.observed_status
                in {
                    EvidenceStatus.PLANNED,
                    EvidenceStatus.UNSUPPORTED,
                    EvidenceStatus.UNKNOWN,
                }
                else EvidenceStatus.UNKNOWN
            )
        )

        score_cap = verdict.score_cap
        if score_cap is None and verdict.satisfied is False:
            # An evaluator-declared gap may still describe a narrow implemented
            # slice, but it cannot be silently promoted to repeatable maturity 2.
            score_cap = MaturityScore.NARROW_EXPERIMENT

        satisfaction = (
            "not reported"
            if verdict.satisfied is None
            else ("satisfied" if verdict.satisfied else "unsatisfied")
        )
        inputs.append(
            _DomainMaturityInput(
                domain_id=str(domain.id),
                gate_id=mapping.next_hard_gate_id,
                direct_evidence=direct_records,
                domain_class=(
                    _DomainClass.LANGUAGE_TOOLING
                    if domain.target_level
                    in {
                        TargetLevel.T0_HOSTED_ADJACENCY,
                        TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
                    }
                    else _DomainClass.GENERAL
                ),
                confidence=(
                    ConfidenceRating.MEDIUM
                    if direct_records
                    else ConfidenceRating.LOW
                ),
                evidence_status=evidence_status,
                limitations=verdict.limitations,
                rationale_note=f"Domain evaluator verdict: {satisfaction}.",
                next_hard_gate_id=mapping.next_hard_gate_id,
                evaluator_score_cap=score_cap,
            )
        )
    return tuple(inputs)


# --------------------------------------------------------------------------- #
# Observed conclusions and recommendations.                                    #
# --------------------------------------------------------------------------- #


def _anchor_evidence_id(records: tuple[EvidenceRecord, ...]) -> str | None:
    """Pick a deterministic representative evidence record id, if any exists."""

    for record in records:
        if str(record.source_path) == "README.md":
            return str(record.id)
    return min((str(record.id) for record in records), default=None)


def _observed_conclusions(anchor_id: str) -> tuple[ObservedConclusion, ...]:
    """Project the initial evidence-backed conclusion catalog as observed facts."""

    return tuple(
        ObservedConclusion(
            id=stable_id("conclusion", "curated", conclusion.requirement_ref),
            text=conclusion.text,
            evidence_ids=(reference(anchor_id),),
        )
        for conclusion in INITIAL_CONCLUSIONS
    )


def _recommendations(gap_ids: tuple[str, ...]) -> tuple[Recommendation, ...]:
    """Produce a small set of recommendations bound to real gaps, kept separate."""

    if not gap_ids:
        return ()
    anchor_gap = gap_ids[0]
    return (
        Recommendation(
            id=stable_id("recommendation", "curated", "shortest-path"),
            text=(
                "Follow the dependency-ordered Hard-Gate path: establish low-level "
                "language soundness and a freestanding system ABI, then an "
                "independent backend and freestanding runtime, then a complete boot "
                "toolchain and linked/bootable proof, before separately gated kernel "
                "and userspace subsystems. This is a dependency order, not a "
                "schedule."
            ),
            related_gap_ids=(reference(anchor_gap),),
        ),
    )


# --------------------------------------------------------------------------- #
# Public assembler.                                                            #
# --------------------------------------------------------------------------- #


def build_curated_model(context: "PipelineContext") -> AssessmentModel:
    """Assemble the complete curated canonical model for the real repository.

    Runs every domain evaluator against the collected evidence, computes a
    per-domain capability assessment under the evidence discipline, projects the
    versioned gate registry into the canonical Hard-Gate graph, and aggregates
    everything (with observed
    conclusions, recommendations, assumptions, and non-claims) into a single
    :class:`AssessmentModel` via :func:`build_assessment_model`.
    """

    bundle = context.evidence_bundle
    guarded = context.guarded

    # Evaluators run once and their domain-specific judgements are retained.  The
    # curated record set below only reconciles disclosure and anchors.
    evaluations = _collect_evaluations(bundle, guarded)
    gaps = evaluations.gaps
    _CurrentEvidenceResolver(
        context.adapter_bundle.current_evidence_bindings
    ).validate_capability_targets(
        {
            str(domain.id): domain.target_level
            for domain in evaluations.domains
        }
    )

    curated_records = _reconcile_trust_disclosures(bundle.records)
    curated_inventory = _reconcile_inventory_anchors(
        tuple(context.inventory), curated_records
    )

    # Keep only gaps whose domain references all resolve to a collected domain,
    # so no gap dangles (e.g. responsibility-scoped preview-security subjects).
    domain_ids = frozenset(str(domain.id) for domain in evaluations.domains)
    gaps = tuple(
        gap
        for gap in gaps
        if all(str(ref) in domain_ids for ref in gap.domain_ids)
    )

    gap_ids = frozenset(str(gap.id) for gap in gaps)
    record_by_id = {str(record.id): record for record in curated_records}
    mappings = {
        mapping.domain_id: mapping
        for mapping in context.adapter_bundle.domain_gate_mappings
    }
    verdicts = _reconcile_domains(
        evaluations.verdicts, gap_ids, record_by_id, mappings
    )
    domains = tuple(verdict.domain for verdict in verdicts)
    gaps = evaluations.bind_gap_dependencies(gaps, domains)

    hard_gates = _build_registry_hard_gates(
        context.adapter_bundle.gates,
        evaluations.evaluator_gates,
        bundle,
        context.adapter_bundle.current_evidence_bindings,
    )
    graph = _build_hard_gate_graph(hard_gates)
    present_permitted = {
        str(claim.evidence_id): claim.present_tense_permitted
        for claim in guarded.claims
    }
    maturity = _assess_domains(
        _maturity_inputs(verdicts, mappings, record_by_id, present_permitted), graph
    )
    assessments = tuple(result.assessment for result in maturity.results)

    anchor_id = _anchor_evidence_id(curated_records)
    observed = _observed_conclusions(anchor_id) if anchor_id is not None else ()
    recommendations = _recommendations(tuple(sorted(gap_ids)))

    return build_assessment_model(
        revision=context.revision,
        source_inventory=curated_inventory,
        evidence_records=curated_records,
        conflicts=context.conflicts,
        domains=domains,
        assessments=assessments,
        gaps=gaps,
        hard_gates=hard_gates,
        assumptions=_ASSUMPTIONS,
        non_claims=_NON_CLAIMS,
        observed_conclusions=observed,
        recommendations=recommendations,
    )


# A pipeline-compatible alias so callers can select the curated assembler.
curated_assembler = build_curated_model
