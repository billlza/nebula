"""Immutable contracts for per-level target-achievement decisions."""

from __future__ import annotations

from dataclasses import dataclass

from .identifiers import ReferenceId, reference
from .models import MaturityScore, TargetLevel
from .public_api_compat import bind_public_type


_PUBLIC_MODULE = f"{__package__}.target_achievement"


HOSTED_ADJACENCY_LEVEL = TargetLevel.T0_HOSTED_ADJACENCY
DEFAULT_DOMAIN_THRESHOLD = MaturityScore.SUPPORTED_PRODUCTION_CAPABILITY
DEFAULT_GATE_THRESHOLD = MaturityScore.CROSS_HOST_CANDIDATE_CONTRACT
NON_AGGREGATE_STATEMENT = (
    "Target achievement is an all-or-nothing per-level gate on mandatory "
    "domains, Hard-Gates, conflicts, and validation; it produces no total "
    "score, average, percentage, or schedule estimate."
)


@dataclass(frozen=True, slots=True, kw_only=True)
class MandatoryDomainRequirement:
    """A mandatory domain and its independent ordinal threshold."""

    domain_id: str
    target_level: TargetLevel
    minimum_maturity: MaturityScore = DEFAULT_DOMAIN_THRESHOLD

    def __post_init__(self) -> None:
        if not isinstance(self.domain_id, str) or not self.domain_id.strip():
            raise ValueError("domain_id must be a non-empty string")
        if not isinstance(self.target_level, TargetLevel):
            raise TypeError("target_level must be a TargetLevel")
        if not isinstance(self.minimum_maturity, MaturityScore):
            raise TypeError("minimum_maturity must be a MaturityScore")


@dataclass(frozen=True, slots=True, kw_only=True)
class ScopedBlocker:
    """A declared blocker scoped to exactly one target level."""

    id: str
    target_level: TargetLevel
    reason: str
    requirement_refs: tuple[str, ...] = ()
    active: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("id must be a non-empty string")
        if not isinstance(self.target_level, TargetLevel):
            raise TypeError("target_level must be a TargetLevel")
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("reason must be a non-empty string")
        refs = tuple(self.requirement_refs)
        if not all(isinstance(item, str) and item.strip() for item in refs):
            raise ValueError("requirement_refs must be non-empty strings")
        object.__setattr__(self, "requirement_refs", refs)
        if not isinstance(self.active, bool):
            raise TypeError("active must be a bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class ConflictImpact:
    """A blocking evidence conflict projected onto capability domains."""

    conflict_id: str
    blocking: bool
    domain_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.conflict_id, str) or not self.conflict_id.strip():
            raise ValueError("conflict_id must be a non-empty string")
        if not isinstance(self.blocking, bool):
            raise TypeError("blocking must be a bool")
        domains = tuple(self.domain_ids)
        if not all(isinstance(item, str) and item.strip() for item in domains):
            raise ValueError("domain_ids must be non-empty strings")
        object.__setattr__(self, "domain_ids", domains)


@dataclass(frozen=True, slots=True, kw_only=True)
class UnmetDomain:
    """A mandatory domain whose effective maturity is below its threshold."""

    domain_id: ReferenceId
    effective_score: MaturityScore
    required_minimum: MaturityScore

    def __post_init__(self) -> None:
        object.__setattr__(self, "domain_id", reference(self.domain_id))
        if not isinstance(self.effective_score, MaturityScore):
            raise TypeError("effective_score must be a MaturityScore")
        if not isinstance(self.required_minimum, MaturityScore):
            raise TypeError("required_minimum must be a MaturityScore")


@dataclass(frozen=True, slots=True, kw_only=True)
class TargetLevelAchievement:
    """The achievement decision and rationale for one target level."""

    level: TargetLevel
    order: int
    is_hosted_adjacency: bool
    achieved: bool
    validation_ok: bool
    satisfied_mandatory_domain_ids: tuple[ReferenceId, ...]
    unmet_mandatory_domains: tuple[UnmetDomain, ...]
    satisfied_gate_ids: tuple[ReferenceId, ...]
    unsatisfied_gate_ids: tuple[ReferenceId, ...]
    next_hard_gate_id: ReferenceId | None
    blocking_dependency_ids: tuple[ReferenceId, ...]
    active_blockers: tuple[ScopedBlocker, ...]
    blocking_conflict_ids: tuple[ReferenceId, ...]
    limitations: tuple[str, ...]
    rationale: str

    def __post_init__(self) -> None:
        if not isinstance(self.level, TargetLevel):
            raise TypeError("level must be a TargetLevel")
        if not isinstance(self.order, int) or isinstance(self.order, bool):
            raise TypeError("order must be an int")
        for name in ("is_hosted_adjacency", "achieved", "validation_ok"):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"{name} must be a bool")
        object.__setattr__(
            self,
            "satisfied_mandatory_domain_ids",
            tuple(
                sorted(
                    (reference(item) for item in self.satisfied_mandatory_domain_ids),
                    key=str,
                )
            ),
        )
        unmet = tuple(self.unmet_mandatory_domains)
        if not all(isinstance(item, UnmetDomain) for item in unmet):
            raise TypeError("unmet_mandatory_domains must contain UnmetDomain values")
        object.__setattr__(
            self,
            "unmet_mandatory_domains",
            tuple(sorted(unmet, key=lambda item: str(item.domain_id))),
        )
        for name in ("satisfied_gate_ids", "unsatisfied_gate_ids"):
            object.__setattr__(
                self,
                name,
                tuple(sorted((reference(item) for item in getattr(self, name)), key=str)),
            )
        if self.next_hard_gate_id is not None:
            object.__setattr__(
                self, "next_hard_gate_id", reference(self.next_hard_gate_id)
            )
        object.__setattr__(
            self,
            "blocking_dependency_ids",
            tuple(sorted((reference(item) for item in self.blocking_dependency_ids), key=str)),
        )
        blockers = tuple(self.active_blockers)
        if not all(isinstance(item, ScopedBlocker) for item in blockers):
            raise TypeError("active_blockers must contain ScopedBlocker values")
        object.__setattr__(
            self, "active_blockers", tuple(sorted(blockers, key=lambda item: item.id))
        )
        object.__setattr__(
            self,
            "blocking_conflict_ids",
            tuple(sorted((reference(item) for item in self.blocking_conflict_ids), key=str)),
        )
        limitations = tuple(self.limitations)
        if not all(isinstance(item, str) and item.strip() for item in limitations):
            raise ValueError("limitations must be non-empty strings")
        object.__setattr__(self, "limitations", limitations)
        if not isinstance(self.rationale, str) or not self.rationale.strip():
            raise ValueError("rationale must be a non-empty string")
        if self.achieved and (
            self.unmet_mandatory_domains
            or self.unsatisfied_gate_ids
            or self.active_blockers
            or self.blocking_conflict_ids
            or not self.validation_ok
        ):
            raise ValueError("an achieved level cannot carry an unmet condition")


@dataclass(frozen=True, slots=True)
class TargetAchievementReport:
    """All per-level achievement decisions, ordered T0 through T5."""

    results: tuple[TargetLevelAchievement, ...]

    def __post_init__(self) -> None:
        results = tuple(self.results)
        if not all(isinstance(item, TargetLevelAchievement) for item in results):
            raise TypeError("results must contain TargetLevelAchievement values")
        object.__setattr__(
            self, "results", tuple(sorted(results, key=lambda item: item.order))
        )

    def result_for(self, level: TargetLevel) -> TargetLevelAchievement:
        for result in self.results:
            if result.level is level:
                return result
        raise KeyError(f"no achievement result for {level!r}")

    def achieved_levels(self) -> tuple[TargetLevel, ...]:
        return tuple(result.level for result in self.results if result.achieved)

    def is_achieved(self, level: TargetLevel) -> bool:
        return self.result_for(level).achieved


for _public_type in (
    MandatoryDomainRequirement,
    ScopedBlocker,
    ConflictImpact,
    UnmetDomain,
    TargetLevelAchievement,
    TargetAchievementReport,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)


__all__ = [
    "ConflictImpact",
    "DEFAULT_DOMAIN_THRESHOLD",
    "DEFAULT_GATE_THRESHOLD",
    "HOSTED_ADJACENCY_LEVEL",
    "MandatoryDomainRequirement",
    "NON_AGGREGATE_STATEMENT",
    "ScopedBlocker",
    "TargetAchievementReport",
    "TargetLevelAchievement",
    "UnmetDomain",
]
