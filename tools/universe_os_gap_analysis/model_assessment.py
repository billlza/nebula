"""Capability, gate, validation, and aggregate assessment models."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from .identifiers import ReferenceId, StableId, reference
from .model_enums import (
    ConfidenceRating,
    EvidenceStatus,
    FindingSeverity,
    GapCategory,
    MaturityScore,
    Severity,
    TargetLevel,
)
from .model_evidence import EvidenceConflict, EvidenceRecord, SourceInventoryEntry
from .model_normalization import (
    _bind_public_types,
    _enum_values,
    _normalize_id,
    _references,
    _require_enum,
    _require_text,
    _score,
    _sorted_models,
    _strings,
)
from .model_revision import AssessmentRevision


@dataclass(frozen=True, slots=True, kw_only=True)
class CapabilityDomain:
    id: StableId
    name: str
    target_level: TargetLevel
    description: str
    mandatory_for_target: bool
    parent_id: ReferenceId | None = None
    checklist_ids: tuple[ReferenceId, ...] = ()
    evidence_ids: tuple[ReferenceId, ...] = ()
    gap_ids: tuple[ReferenceId, ...] = ()
    dependency_gate_ids: tuple[ReferenceId, ...] = ()

    def __post_init__(self) -> None:
        _normalize_id(self)
        _require_text("name", self.name)
        _require_text("description", self.description)
        _require_enum("target_level", self.target_level, TargetLevel)
        if not isinstance(self.mandatory_for_target, bool):
            raise TypeError("mandatory_for_target must be a bool")
        if self.parent_id is not None:
            object.__setattr__(self, "parent_id", reference(self.parent_id))
        for name in ("checklist_ids", "evidence_ids", "gap_ids", "dependency_gate_ids"):
            object.__setattr__(self, name, _references(getattr(self, name)))


@dataclass(frozen=True, slots=True, kw_only=True)
class CapabilityAssessment:
    domain_id: ReferenceId
    raw_score: MaturityScore
    effective_score: MaturityScore
    confidence: ConfidenceRating
    evidence_status: EvidenceStatus
    evidence_ids: tuple[ReferenceId, ...]
    limitations: tuple[str, ...]
    next_hard_gate_id: ReferenceId
    blocking_dependency_ids: tuple[ReferenceId, ...]
    rationale: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "domain_id", reference(self.domain_id))
        object.__setattr__(self, "raw_score", _score(self.raw_score))
        object.__setattr__(self, "effective_score", _score(self.effective_score))
        if self.effective_score > self.raw_score:
            raise ValueError("effective_score must not exceed raw_score")
        _require_enum("confidence", self.confidence, ConfidenceRating)
        _require_enum("evidence_status", self.evidence_status, EvidenceStatus)
        object.__setattr__(self, "evidence_ids", _references(self.evidence_ids))
        object.__setattr__(self, "limitations", _strings(self.limitations))
        object.__setattr__(self, "next_hard_gate_id", reference(self.next_hard_gate_id))
        object.__setattr__(self, "blocking_dependency_ids", _references(self.blocking_dependency_ids))
        _require_text("rationale", self.rationale)


@dataclass(frozen=True, slots=True, kw_only=True)
class GapEntry:
    id: StableId
    title: str
    primary_category: GapCategory
    secondary_categories: tuple[GapCategory, ...]
    domain_ids: tuple[ReferenceId, ...]
    current_status: EvidenceStatus
    target_level: TargetLevel
    severity: Severity
    dependencies: tuple[ReferenceId, ...]
    acceptance_evidence: tuple[str, ...]
    recommended_owner_area: str
    dependency_criticality: int
    safety_impact: int
    claim_risk: int
    target_unblock_value: int
    observed_fact: str
    recommendation: str

    def __post_init__(self) -> None:
        _normalize_id(self)
        _require_text("title", self.title)
        _require_enum("primary_category", self.primary_category, GapCategory)
        secondary = _enum_values(self.secondary_categories, GapCategory)
        if self.primary_category in secondary:
            raise ValueError("secondary_categories must not repeat primary_category")
        object.__setattr__(self, "secondary_categories", secondary)
        object.__setattr__(self, "domain_ids", _references(self.domain_ids, minimum=1))
        _require_enum("current_status", self.current_status, EvidenceStatus)
        _require_enum("target_level", self.target_level, TargetLevel)
        _require_enum("severity", self.severity, Severity)
        object.__setattr__(self, "dependencies", _references(self.dependencies))
        object.__setattr__(
            self,
            "acceptance_evidence",
            _strings(self.acceptance_evidence, minimum=1),
        )
        for name in ("recommended_owner_area", "observed_fact", "recommendation"):
            _require_text(name, getattr(self, name))
        for name in (
            "dependency_criticality", "safety_impact", "claim_risk", "target_unblock_value"
        ):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")


@dataclass(frozen=True, slots=True, kw_only=True)
class HardGate:
    id: StableId
    title: str
    target_level: TargetLevel
    status: EvidenceStatus
    maturity_score: MaturityScore
    dependency_ids: tuple[ReferenceId, ...]
    blocking_domain_ids: tuple[ReferenceId, ...]
    evidence_ids: tuple[ReferenceId, ...]
    acceptance_evidence: tuple[str, ...]
    non_claims: tuple[str, ...]
    owner_area: str
    parallel_branch: str | None = None
    join_gate_ids: tuple[ReferenceId, ...] = ()

    def __post_init__(self) -> None:
        _normalize_id(self)
        _require_text("title", self.title)
        _require_enum("target_level", self.target_level, TargetLevel)
        _require_enum("status", self.status, EvidenceStatus)
        object.__setattr__(self, "maturity_score", _score(self.maturity_score))
        for name in ("dependency_ids", "blocking_domain_ids", "evidence_ids", "join_gate_ids"):
            object.__setattr__(self, name, _references(getattr(self, name)))
        object.__setattr__(
            self,
            "acceptance_evidence",
            _strings(self.acceptance_evidence, minimum=1),
        )
        object.__setattr__(self, "non_claims", _strings(self.non_claims))
        _require_text("owner_area", self.owner_area)
        if self.parallel_branch is not None:
            _require_text("parallel_branch", self.parallel_branch)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservedConclusion:
    id: StableId
    text: str
    evidence_ids: tuple[ReferenceId, ...]

    def __post_init__(self) -> None:
        _normalize_id(self)
        _require_text("text", self.text)
        object.__setattr__(self, "evidence_ids", _references(self.evidence_ids, minimum=1))


@dataclass(frozen=True, slots=True, kw_only=True)
class Recommendation:
    id: StableId
    text: str
    related_gap_ids: tuple[ReferenceId, ...]

    def __post_init__(self) -> None:
        _normalize_id(self)
        _require_text("text", self.text)
        object.__setattr__(
            self,
            "related_gap_ids",
            _references(self.related_gap_ids, minimum=1),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ValidationFinding:
    severity: FindingSeverity
    code: str
    requirement_refs: tuple[str, ...]
    object_refs: tuple[ReferenceId, ...]

    @classmethod
    def from_references(
        cls,
        *,
        severity: FindingSeverity,
        code: str,
        requirement_refs: Iterable[str],
        object_refs: Iterable[str],
    ) -> ValidationFinding:
        """Validate string references collected by renderers and model checks."""

        return cls(
            severity=severity,
            code=code,
            requirement_refs=tuple(requirement_refs),
            object_refs=tuple(reference(item) for item in object_refs),
        )

    def __post_init__(self) -> None:
        _require_enum("severity", self.severity, FindingSeverity)
        _require_text("code", self.code)
        object.__setattr__(self, "requirement_refs", _strings(self.requirement_refs))
        object.__setattr__(self, "object_refs", _references(self.object_refs))


@dataclass(frozen=True, slots=True, kw_only=True)
class ValidationResult:
    valid: bool
    findings: tuple[ValidationFinding, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.valid, bool):
            raise TypeError("valid must be a bool")
        findings = tuple(self.findings)
        if not all(isinstance(item, ValidationFinding) for item in findings):
            raise TypeError("findings must contain ValidationFinding values")
        findings = tuple(
            sorted(
                findings,
                key=lambda item: (
                    item.severity.value,
                    item.code,
                    tuple(item.requirement_refs),
                    tuple(str(ref) for ref in item.object_refs),
                ),
            )
        )
        object.__setattr__(self, "findings", findings)
        if self.valid and any(item.severity is FindingSeverity.ERROR for item in findings):
            raise ValueError("valid result cannot contain error findings")


@dataclass(frozen=True, slots=True, kw_only=True)
class AssessmentModel:
    revision: AssessmentRevision
    source_inventory: tuple[SourceInventoryEntry, ...] = ()
    evidence_records: tuple[EvidenceRecord, ...] = ()
    conflicts: tuple[EvidenceConflict, ...] = ()
    target_levels: tuple[TargetLevel, ...] = ()
    domains: tuple[CapabilityDomain, ...] = ()
    assessments: tuple[CapabilityAssessment, ...] = ()
    gaps: tuple[GapEntry, ...] = ()
    hard_gates: tuple[HardGate, ...] = ()
    assumptions: tuple[str, ...] = ()
    non_claims: tuple[str, ...] = ()
    observed_conclusions: tuple[ObservedConclusion, ...] = ()
    recommendations: tuple[Recommendation, ...] = ()
    validation: ValidationResult = field(default_factory=lambda: ValidationResult(valid=False))

    def __post_init__(self) -> None:
        if not isinstance(self.revision, AssessmentRevision):
            raise TypeError("revision must be an AssessmentRevision")
        model_collections = (
            ("source_inventory", SourceInventoryEntry),
            ("evidence_records", EvidenceRecord),
            ("conflicts", EvidenceConflict),
            ("domains", CapabilityDomain),
            ("gaps", GapEntry),
            ("hard_gates", HardGate),
            ("observed_conclusions", ObservedConclusion),
            ("recommendations", Recommendation),
        )
        for name, model_type in model_collections:
            values = tuple(getattr(self, name))
            if not all(isinstance(value, model_type) for value in values):
                raise TypeError(f"{name} must contain {model_type.__name__} values")
            object.__setattr__(self, name, _sorted_models(values, "id"))
        assessments = tuple(self.assessments)
        if not all(isinstance(value, CapabilityAssessment) for value in assessments):
            raise TypeError("assessments must contain CapabilityAssessment values")
        object.__setattr__(self, "assessments", _sorted_models(assessments, "domain_id"))
        object.__setattr__(self, "target_levels", _enum_values(self.target_levels, TargetLevel))
        object.__setattr__(self, "assumptions", _strings(self.assumptions))
        object.__setattr__(self, "non_claims", _strings(self.non_claims))
        if not isinstance(self.validation, ValidationResult):
            raise TypeError("validation must be a ValidationResult")

    def canonical_reference_ids(self) -> frozenset[str]:
        """Object identifiers shared by model validation and report renderers."""

        ids = {str(self.revision.repository_root_id)}
        for items in (
            self.source_inventory,
            self.evidence_records,
            self.conflicts,
            self.domains,
            self.gaps,
            self.hard_gates,
            self.observed_conclusions,
            self.recommendations,
        ):
            ids.update(str(item.id) for item in items)
        return frozenset(ids)


_bind_public_types(
    CapabilityDomain,
    CapabilityAssessment,
    GapEntry,
    HardGate,
    ObservedConclusion,
    Recommendation,
    ValidationFinding,
    ValidationResult,
    AssessmentModel,
)
