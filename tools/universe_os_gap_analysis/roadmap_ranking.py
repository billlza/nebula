"""Deterministic lexicographic gap ranking."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .gap_register import GapRegister
from .identifiers import ReferenceId, reference
from .models import GapEntry
from .public_api_compat import bind_public_function, bind_public_type


PRIORITY_DIMENSIONS: tuple[str, ...] = (
    "dependency_criticality",
    "safety_impact",
    "claim_risk",
    "target_unblock_value",
)


def gap_priority_key(gap: GapEntry) -> tuple[int, int, int, int, str]:
    """Return the independent-dimension priority key, most urgent first."""

    if not isinstance(gap, GapEntry):
        raise TypeError("gap must be a GapEntry")
    return (
        -int(gap.dependency_criticality),
        -int(gap.safety_impact),
        -int(gap.claim_risk),
        -int(gap.target_unblock_value),
        str(gap.id),
    )


def rank_gaps(gaps: GapRegister | Iterable[GapEntry]) -> tuple[GapEntry, ...]:
    """Return gaps in a stable strict lexicographic priority order."""

    entries = tuple(gaps.gaps) if isinstance(gaps, GapRegister) else tuple(gaps)
    if not all(isinstance(gap, GapEntry) for gap in entries):
        raise TypeError("gaps must contain GapEntry values")
    return tuple(sorted(entries, key=gap_priority_key))


@dataclass(frozen=True, slots=True)
class GapRanking:
    """A deterministic, strict lexicographic priority ranking of gaps."""

    ranked_gaps: tuple[GapEntry, ...] = ()

    def __post_init__(self) -> None:
        entries = tuple(self.ranked_gaps)
        if not all(isinstance(gap, GapEntry) for gap in entries):
            raise TypeError("ranked_gaps must contain GapEntry values")
        object.__setattr__(
            self, "ranked_gaps", tuple(sorted(entries, key=gap_priority_key))
        )

    def rank_of(self, gap_id: str) -> int:
        target = str(gap_id)
        for index, gap in enumerate(self.ranked_gaps):
            if str(gap.id) == target:
                return index
        raise KeyError(f"unknown gap id: {gap_id!r}")

    @property
    def gap_ids(self) -> tuple[ReferenceId, ...]:
        return tuple(reference(gap.id) for gap in self.ranked_gaps)

    def observed_facts(self) -> tuple[tuple[ReferenceId, str], ...]:
        return tuple(
            (reference(gap.id), gap.observed_fact) for gap in self.ranked_gaps
        )

    def recommendations(self) -> tuple[tuple[ReferenceId, str], ...]:
        return tuple(
            (reference(gap.id), gap.recommendation) for gap in self.ranked_gaps
        )

    def __len__(self) -> int:
        return len(self.ranked_gaps)


def rank_gap_register(register: GapRegister) -> GapRanking:
    """Build a ranking from a validated gap register."""

    if not isinstance(register, GapRegister):
        raise TypeError("register must be a GapRegister")
    return GapRanking(ranked_gaps=register.gaps)


_FACADE_MODULE = "tools.universe_os_gap_analysis.roadmap"
bind_public_function(gap_priority_key, _FACADE_MODULE)
bind_public_function(rank_gaps, _FACADE_MODULE)
bind_public_type(GapRanking, _FACADE_MODULE)
bind_public_function(rank_gap_register, _FACADE_MODULE)


__all__ = [
    "GapRanking",
    "PRIORITY_DIMENSIONS",
    "gap_priority_key",
    "rank_gap_register",
    "rank_gaps",
]
