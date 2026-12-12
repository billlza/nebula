"""Immutable public value types for the boot evaluator.

The facade keeps the historical qualified names for reflection and pickle
payloads.  Catalog data and evaluation policy live in higher-level modules so
this module remains the dependency root of the boot evaluator.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..identifiers import ReferenceId, StableId, reference, stable_id
from ..models import EvidenceStatus, GapCategory, MaturityScore, TargetLevel
from ..public_api_compat import bind_public_type


class BootStageKind(Enum):
    """Whether a chain node is a boot stage or an upstream candidate."""

    BOOT_STAGE = "boot_stage"
    UPSTREAM_CANDIDATE = "upstream_candidate"


@dataclass(frozen=True, slots=True, kw_only=True)
class BootGateSpec:
    """A declarative specification of one pre-kernel candidate-chain node."""

    key: str
    title: str
    target_level: TargetLevel
    kind: BootStageKind
    dependency_keys: tuple[str, ...]
    requirement_refs: tuple[str, ...]
    acceptance_evidence: tuple[str, ...]
    non_claims: tuple[str, ...]
    owner_area: str
    markers: tuple[str, ...] = ()
    parent_capability_id: StableId | None = None
    parallel_branch: str | None = None
    is_join_gate: bool = False
    is_primitive_object: bool = False
    gap_category: GapCategory = GapCategory.IMPLEMENTATION

    def __post_init__(self) -> None:
        if not self.key.strip():
            raise ValueError("gate key must not be empty")
        if not self.title.strip():
            raise ValueError("gate title must not be empty")
        if not isinstance(self.target_level, TargetLevel):
            raise TypeError("target_level must be a TargetLevel")
        if not isinstance(self.kind, BootStageKind):
            raise TypeError("kind must be a BootStageKind")
        if not isinstance(self.gap_category, GapCategory):
            raise TypeError("gap_category must be a GapCategory")
        for name in ("requirement_refs", "acceptance_evidence"):
            if not tuple(getattr(self, name)):
                raise ValueError(f"{name} must not be empty")
        if self.parent_capability_id is not None:
            object.__setattr__(
                self, "parent_capability_id", StableId(self.parent_capability_id)
            )
        if self.kind is BootStageKind.BOOT_STAGE and self.parent_capability_id is None:
            raise ValueError("a boot stage must declare a parent capability")

    @property
    def gate_id(self) -> StableId:
        return stable_id("gate", "boot", self.key)

    @property
    def domain_id(self) -> StableId:
        return stable_id("domain", "boot", self.key)

    @property
    def gap_id(self) -> StableId:
        return stable_id("gap", "boot", self.key)


@dataclass(frozen=True, slots=True, kw_only=True)
class BootStageAssessment:
    """Per-node assessment: observed status, maturity, evidence, and satisfaction."""

    key: str
    gate_id: ReferenceId
    kind: BootStageKind
    observed_status: EvidenceStatus
    maturity: MaturityScore
    supporting_evidence_ids: tuple[ReferenceId, ...]
    satisfied: bool
    parallel_branch: str | None
    is_primitive_object: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "gate_id", reference(self.gate_id))
        object.__setattr__(
            self,
            "supporting_evidence_ids",
            tuple(
                sorted(
                    {reference(value) for value in self.supporting_evidence_ids},
                    key=str,
                )
            ),
        )


# Preserve the qualified names used by existing pickle payloads while the
# facade continues to re-export the canonical type objects.
_PUBLIC_MODULE = "tools.universe_os_gap_analysis.evaluators.boot"
for _public_type in (BootStageKind, BootGateSpec, BootStageAssessment):
    bind_public_type(_public_type, _PUBLIC_MODULE)


__all__ = ["BootGateSpec", "BootStageAssessment", "BootStageKind"]
