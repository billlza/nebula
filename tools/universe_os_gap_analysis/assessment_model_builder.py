"""Assembly helpers for the single canonical UniverseOS assessment model."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable

from .models import (
    AssessmentModel,
    AssessmentRevision,
    CapabilityAssessment,
    CapabilityDomain,
    EvidenceConflict,
    EvidenceRecord,
    GapEntry,
    HardGate,
    ObservedConclusion,
    Recommendation,
    SourceInventoryEntry,
    TargetLevel,
    ValidationResult,
)
from .public_api_compat import bind_public_function
from .validator import validate_assessment_model


def build_assessment_model(
    *,
    revision: AssessmentRevision,
    source_inventory: Iterable[SourceInventoryEntry] = (),
    evidence_records: Iterable[EvidenceRecord] = (),
    conflicts: Iterable[EvidenceConflict] = (),
    target_levels: Iterable[TargetLevel] | None = None,
    domains: Iterable[CapabilityDomain] = (),
    assessments: Iterable[CapabilityAssessment] = (),
    gaps: Iterable[GapEntry] = (),
    hard_gates: Iterable[HardGate] = (),
    assumptions: Iterable[str] = (),
    non_claims: Iterable[str] = (),
    observed_conclusions: Iterable[ObservedConclusion] = (),
    recommendations: Iterable[Recommendation] = (),
    validate: bool = True,
) -> AssessmentModel:
    """Aggregate earlier stage outputs into the one canonical model."""

    if not isinstance(revision, AssessmentRevision):
        raise TypeError("revision must be an AssessmentRevision")
    levels = tuple(TargetLevel) if target_levels is None else tuple(target_levels)
    model = AssessmentModel(
        revision=revision,
        source_inventory=tuple(source_inventory),
        evidence_records=tuple(evidence_records),
        conflicts=tuple(conflicts),
        target_levels=levels,
        domains=tuple(domains),
        assessments=tuple(assessments),
        gaps=tuple(gaps),
        hard_gates=tuple(hard_gates),
        assumptions=tuple(assumptions),
        non_claims=tuple(non_claims),
        observed_conclusions=tuple(observed_conclusions),
        recommendations=tuple(recommendations),
    )
    if not validate:
        return model
    return _with_validation(model, validate_assessment_model(model))


def canonical_reference_ids(model: AssessmentModel) -> frozenset[str]:
    """Return every object identifier the canonical model defines."""

    return model.canonical_reference_ids()


def _with_validation(
    model: AssessmentModel, result: ValidationResult
) -> AssessmentModel:
    return dataclasses.replace(model, validation=result)


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.model_builder"
bind_public_function(build_assessment_model, _PUBLIC_MODULE)
bind_public_function(canonical_reference_ids, _PUBLIC_MODULE)
