"""Immutable result values returned by ABI/backend evaluation."""

from __future__ import annotations

from dataclasses import dataclass

from ..claim_guard import (
    PRIMITIVE_OBJECT_FORBIDDEN_TERMS,
    PRIMITIVE_OBJECT_SCOPE_NOTE,
    PRIMITIVE_OBJECT_WORDING,
)
from ..identifiers import ReferenceId, reference
from ..models import CapabilityDomain, EvidenceStatus, GapEntry
from ..public_api_compat import bind_public_type
from .abi_backend_types import AbiScope


@dataclass(frozen=True, slots=True, kw_only=True)
class AbiBackendDomainDraft:
    """A per-capability draft: domain, observed evidence, and classification."""

    domain: CapabilityDomain
    scope: AbiScope | None
    observed_status: EvidenceStatus
    supporting_evidence_ids: tuple[ReferenceId, ...]
    limitations: tuple[str, ...]
    satisfied: bool
    gap_id: ReferenceId | None

    def __post_init__(self) -> None:
        if not isinstance(self.domain, CapabilityDomain):
            raise TypeError("domain must be a CapabilityDomain")
        if self.scope is not None and not isinstance(self.scope, AbiScope):
            raise TypeError("scope must be an AbiScope or None")
        object.__setattr__(
            self,
            "supporting_evidence_ids",
            tuple(sorted({reference(value) for value in self.supporting_evidence_ids}, key=str)),
        )
        object.__setattr__(self, "limitations", tuple(self.limitations))
        if not isinstance(self.satisfied, bool):
            raise TypeError("satisfied must be a bool")
        if self.gap_id is not None:
            object.__setattr__(self, "gap_id", reference(self.gap_id))


@dataclass(frozen=True, slots=True)
class T1IndependenceAssessment:
    """Requirement 7.4 / 7.5: whether T1 independence is blocked, and why."""

    generated_cpp_dependency: bool
    external_clang_dependency: bool
    dependency_inventory_complete: bool
    accepted_independent_bootstrap: bool
    achieved: bool
    blocking_reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        for name in (
            "generated_cpp_dependency",
            "external_clang_dependency",
            "dependency_inventory_complete",
            "accepted_independent_bootstrap",
            "achieved",
        ):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"{name} must be a bool")
        object.__setattr__(self, "blocking_reasons", tuple(self.blocking_reasons))
        if self.achieved and self.blocking_reasons:
            raise ValueError("an achieved T1 assessment cannot carry blocking reasons")
        if not self.achieved and not self.blocking_reasons:
            raise ValueError("an unachieved T1 assessment must record blocking reasons")


@dataclass(frozen=True, slots=True)
class PrimitiveObjectFinding:
    """Requirement 7.6: the fixed wording bound for the primitive object gate."""

    gate_passed: bool
    wording: str = PRIMITIVE_OBJECT_WORDING
    scope_note: str = PRIMITIVE_OBJECT_SCOPE_NOTE
    forbidden_terms: tuple[str, ...] = PRIMITIVE_OBJECT_FORBIDDEN_TERMS

    def __post_init__(self) -> None:
        if not isinstance(self.gate_passed, bool):
            raise TypeError("gate_passed must be a bool")
        object.__setattr__(self, "forbidden_terms", tuple(self.forbidden_terms))

    def wording_asserts_forbidden(self, text: str) -> tuple[str, ...]:
        """Return any forbidden terms present in ``text`` (empty when compliant)."""

        lowered = text.lower()
        return tuple(term for term in self.forbidden_terms if term in lowered)


@dataclass(frozen=True, slots=True)
class AbiBackendEvaluation:
    """The evaluator output: domain drafts, gaps, and headline classifications."""

    domain_drafts: tuple[AbiBackendDomainDraft, ...]
    gaps: tuple[GapEntry, ...]
    t1_independence: T1IndependenceAssessment
    primitive_object: PrimitiveObjectFinding

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "domain_drafts",
            tuple(sorted(self.domain_drafts, key=lambda draft: str(draft.domain.id))),
        )
        object.__setattr__(self, "gaps", tuple(sorted(self.gaps, key=lambda gap: str(gap.id))))
        if not isinstance(self.t1_independence, T1IndependenceAssessment):
            raise TypeError("t1_independence must be a T1IndependenceAssessment")
        if not isinstance(self.primitive_object, PrimitiveObjectFinding):
            raise TypeError("primitive_object must be a PrimitiveObjectFinding")

    def draft_for(self, capability_id: str) -> AbiBackendDomainDraft | None:
        target = str(capability_id)
        for draft in self.domain_drafts:
            if str(draft.domain.id) == target:
                return draft
        return None

    def draft_for_scope(self, scope: AbiScope) -> AbiBackendDomainDraft | None:
        for draft in self.domain_drafts:
            if draft.scope is scope:
                return draft
        return None

    def gap_for(self, capability_id: str) -> GapEntry | None:
        target = str(capability_id)
        for gap in self.gaps:
            if target in {str(ref) for ref in gap.domain_ids}:
                return gap
        return None

    @property
    def t1_achieved(self) -> bool:
        return self.t1_independence.achieved


# Preserve the qualified names used by existing pickles while the facade
# continues to re-export these public result types.
_PUBLIC_MODULE = "tools.universe_os_gap_analysis.evaluators.abi_backend"
for _public_type in (
    AbiBackendDomainDraft,
    T1IndependenceAssessment,
    PrimitiveObjectFinding,
    AbiBackendEvaluation,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)


__all__ = [
    "AbiBackendDomainDraft",
    "AbiBackendEvaluation",
    "PrimitiveObjectFinding",
    "T1IndependenceAssessment",
]
