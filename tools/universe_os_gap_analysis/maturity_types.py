"""Immutable inputs and results for the ordinal maturity assessor.

The scoring algorithm remains in :mod:`maturity`; this module contains only
validated data contracts so evaluators and renderers can share them without
coupling to graph traversal or scoring control flow.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping

from .identifiers import ReferenceId, reference
from .models import (
    CapabilityAssessment,
    ConfidenceRating,
    EvidenceRecord,
    EvidenceStatus,
    MaturityScore,
)
from .public_api_compat import bind_public_type


_PUBLIC_MODULE = f"{__package__}.maturity"


class DomainClass(str, Enum):
    """Whether a domain is subject to the named language/tooling maturity cap."""

    LANGUAGE_TOOLING = "language_tooling"
    GENERAL = "general"


@dataclass(frozen=True, slots=True, kw_only=True)
class DomainMaturityInput:
    """Direct evidence and explicit higher-rung signals for one capability."""

    domain_id: str
    gate_id: str
    direct_evidence: tuple[EvidenceRecord, ...] = ()
    domain_class: DomainClass = DomainClass.GENERAL
    confidence: ConfidenceRating = ConfidenceRating.LOW
    evidence_status: EvidenceStatus = EvidenceStatus.UNKNOWN
    limitations: tuple[str, ...] = ()
    rationale_note: str = ""
    next_hard_gate_id: str | None = None
    evaluator_score_cap: MaturityScore | None = None
    cross_host_candidate_contract: bool = False
    migration_rollback: bool = False
    release_review: bool = False
    supported_production: bool = False
    mature_ecosystem: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.domain_id, str) or not self.domain_id.strip():
            raise ValueError("domain_id must be a non-empty string")
        if not isinstance(self.gate_id, str) or not self.gate_id.strip():
            raise ValueError("gate_id must be a non-empty string")
        evidence = tuple(self.direct_evidence)
        if not all(isinstance(item, EvidenceRecord) for item in evidence):
            raise TypeError("direct_evidence must contain EvidenceRecord values")
        object.__setattr__(self, "direct_evidence", evidence)
        if not isinstance(self.domain_class, DomainClass):
            raise TypeError("domain_class must be a DomainClass")
        if not isinstance(self.confidence, ConfidenceRating):
            raise TypeError("confidence must be a ConfidenceRating")
        if not isinstance(self.evidence_status, EvidenceStatus):
            raise TypeError("evidence_status must be an EvidenceStatus")
        limitations = tuple(self.limitations)
        if not all(isinstance(item, str) and item.strip() for item in limitations):
            raise ValueError("limitations must be non-empty strings")
        object.__setattr__(self, "limitations", limitations)
        for name in (
            "cross_host_candidate_contract",
            "migration_rollback",
            "release_review",
            "supported_production",
            "mature_ecosystem",
        ):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"{name} must be a bool")
        if self.next_hard_gate_id is not None and (
            not isinstance(self.next_hard_gate_id, str)
            or not self.next_hard_gate_id.strip()
        ):
            raise ValueError("next_hard_gate_id must be a non-empty string or None")
        if self.evaluator_score_cap is not None and not isinstance(
            self.evaluator_score_cap, MaturityScore
        ):
            raise TypeError("evaluator_score_cap must be a MaturityScore or None")

    @property
    def score_three_ready(self) -> bool:
        """Whether every score-three condition is explicitly demonstrated."""

        return (
            self.cross_host_candidate_contract
            and self.migration_rollback
            and self.release_review
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CapStep:
    """One blocking-dependency cap considered for a domain."""

    dependency_gate_id: ReferenceId
    dependency_effective_score: MaturityScore
    cap_rationale: str
    binding: bool

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "dependency_gate_id", reference(self.dependency_gate_id)
        )
        if not isinstance(self.dependency_effective_score, MaturityScore):
            raise TypeError("dependency_effective_score must be a MaturityScore")
        if not isinstance(self.cap_rationale, str) or not self.cap_rationale.strip():
            raise ValueError("cap_rationale must be a non-empty string")
        if not isinstance(self.binding, bool):
            raise TypeError("binding must be a bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class DomainMaturityResult:
    """A capability assessment plus its raw/effective capping trace."""

    assessment: CapabilityAssessment
    raw_score: MaturityScore
    effective_score: MaturityScore
    cap_trace: tuple[CapStep, ...]
    language_tooling_capped: bool

    def __post_init__(self) -> None:
        if not isinstance(self.assessment, CapabilityAssessment):
            raise TypeError("assessment must be a CapabilityAssessment")
        for name in ("raw_score", "effective_score"):
            if not isinstance(getattr(self, name), MaturityScore):
                raise TypeError(f"{name} must be a MaturityScore")
        if self.effective_score > self.raw_score:
            raise ValueError("effective_score must not exceed raw_score")
        cap_trace = tuple(self.cap_trace)
        if not all(isinstance(step, CapStep) for step in cap_trace):
            raise TypeError("cap_trace must contain CapStep values")
        object.__setattr__(
            self,
            "cap_trace",
            tuple(sorted(cap_trace, key=lambda step: str(step.dependency_gate_id))),
        )
        if not isinstance(self.language_tooling_capped, bool):
            raise TypeError("language_tooling_capped must be a bool")

    @property
    def domain_id(self) -> ReferenceId:
        return self.assessment.domain_id


@dataclass(frozen=True, slots=True)
class MaturityAssessment:
    """All domain results and propagated effective gate scores."""

    results: tuple[DomainMaturityResult, ...]
    gate_effective_scores: Mapping[str, MaturityScore]

    def __post_init__(self) -> None:
        results = tuple(self.results)
        if not all(isinstance(item, DomainMaturityResult) for item in results):
            raise TypeError("results must contain DomainMaturityResult values")
        object.__setattr__(
            self,
            "results",
            tuple(sorted(results, key=lambda item: str(item.domain_id))),
        )
        object.__setattr__(
            self,
            "gate_effective_scores",
            {str(key): value for key, value in dict(self.gate_effective_scores).items()},
        )

    @property
    def assessments(self) -> tuple[CapabilityAssessment, ...]:
        return tuple(result.assessment for result in self.results)

    def result_for(self, domain_id: str) -> DomainMaturityResult | None:
        target = str(domain_id)
        for result in self.results:
            if str(result.domain_id) == target:
                return result
        return None

    def effective_score_of(self, domain_id: str) -> MaturityScore:
        result = self.result_for(domain_id)
        if result is None:
            raise KeyError(f"unknown domain id: {domain_id!r}")
        return result.effective_score

    def gate_effective_score_of(self, gate_id: str) -> MaturityScore:
        key = str(gate_id)
        if key not in self.gate_effective_scores:
            raise KeyError(f"unknown gate id: {gate_id!r}")
        return self.gate_effective_scores[key]


for _public_type in (
    DomainClass,
    DomainMaturityInput,
    CapStep,
    DomainMaturityResult,
    MaturityAssessment,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)


__all__ = [
    "CapStep",
    "DomainClass",
    "DomainMaturityInput",
    "DomainMaturityResult",
    "MaturityAssessment",
]
