"""Stable public facade for gap ranking and the parallel roadmap."""

from __future__ import annotations

import typing as _typing

# Keep the original dataclasses imports visible to static type checkers.
from dataclasses import dataclass, field
from enum import Enum

from . import identifiers as _identifiers
from . import models as _models
from .gap_register import GapRegister
from .identifiers import ReferenceId
from .roadmap_graph import ParallelRoadmap, build_parallel_roadmap
from .roadmap_ranking import (
    PRIORITY_DIMENSIONS,
    GapRanking,
    gap_priority_key,
    rank_gap_register,
    rank_gaps,
)
from .roadmap_types import (
    NON_AGGREGATE_STATEMENT,
    RMP_CYCLE,
    RMP_DUPLICATE_WORKSTREAM,
    RMP_ILLEGAL_JOIN,
    RMP_MISSING_NARRATIVE,
    RMP_SELF_DEPENDENCY,
    RMP_UNKNOWN_DEPENDENCY,
    RMP_UNKNOWN_WORKSTREAM,
    RoadmapError,
    RoadmapLane,
    RoadmapWorkstream,
)

# Direct imports retain these names outside the curated __all__ list.
Iterable = _typing.Iterable
Mapping = _typing.Mapping
reference = _identifiers.reference
StableId = _identifiers.StableId
GapEntry = _models.GapEntry


@dataclass(frozen=True, slots=True)
class GapRoadmap:
    """Pair ranked gaps with a validated roadmap without mixing narratives."""

    ranking: GapRanking
    roadmap: ParallelRoadmap

    def __post_init__(self) -> None:
        if not isinstance(self.ranking, GapRanking):
            raise TypeError("ranking must be a GapRanking")
        if not isinstance(self.roadmap, ParallelRoadmap):
            raise TypeError("roadmap must be a ParallelRoadmap")

    def observed_facts(self) -> tuple[tuple[ReferenceId, str], ...]:
        return self.ranking.observed_facts() + self.roadmap.observed_facts()

    def recommendations(self) -> tuple[tuple[ReferenceId, str], ...]:
        return self.ranking.recommendations() + self.roadmap.recommendations()


def build_gap_roadmap(
    register: GapRegister,
    *,
    roadmap: ParallelRoadmap | None = None,
) -> GapRoadmap:
    """Combine a validated gap register with the parallel roadmap."""

    if not isinstance(register, GapRegister):
        raise TypeError("register must be a GapRegister")
    if roadmap is None:
        roadmap = build_parallel_roadmap()
    elif not isinstance(roadmap, ParallelRoadmap):
        raise TypeError("roadmap must be a ParallelRoadmap")
    return GapRoadmap(ranking=rank_gap_register(register), roadmap=roadmap)


__all__ = [
    "GapRanking",
    "GapRoadmap",
    "NON_AGGREGATE_STATEMENT",
    "PRIORITY_DIMENSIONS",
    "ParallelRoadmap",
    "RMP_CYCLE",
    "RMP_DUPLICATE_WORKSTREAM",
    "RMP_ILLEGAL_JOIN",
    "RMP_MISSING_NARRATIVE",
    "RMP_SELF_DEPENDENCY",
    "RMP_UNKNOWN_DEPENDENCY",
    "RMP_UNKNOWN_WORKSTREAM",
    "RoadmapError",
    "RoadmapLane",
    "RoadmapWorkstream",
    "build_gap_roadmap",
    "build_parallel_roadmap",
    "gap_priority_key",
    "rank_gap_register",
    "rank_gaps",
]
