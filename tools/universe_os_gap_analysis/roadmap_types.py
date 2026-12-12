"""Public workstream types and fail-closed roadmap errors."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from .identifiers import ReferenceId, StableId, reference
from .public_api_compat import bind_public_type


RMP_DUPLICATE_WORKSTREAM = "RMP-DUPLICATE-WORKSTREAM"
RMP_UNKNOWN_DEPENDENCY = "RMP-UNKNOWN-DEPENDENCY"
RMP_SELF_DEPENDENCY = "RMP-SELF-DEPENDENCY"
RMP_ILLEGAL_JOIN = "RMP-ILLEGAL-JOIN"
RMP_CYCLE = "RMP-CYCLE"
RMP_MISSING_NARRATIVE = "RMP-MISSING-NARRATIVE"
RMP_UNKNOWN_WORKSTREAM = "RMP-UNKNOWN-WORKSTREAM"

NON_AGGREGATE_STATEMENT = (
    "Gap priority is a strict lexicographic ordering over dependency "
    "criticality, safety impact, claim risk, and target-unblock value, then "
    "stable identifier; the heterogeneous dimensions are never summed, and the "
    "roadmap ordering is a dependency frontier, not a schedule or effort total."
)


class RoadmapError(ValueError):
    """A fail-closed roadmap error carrying an ``RMP-*`` code and object refs."""

    def __init__(
        self, code: str, message: str, object_refs: Iterable[str] = ()
    ) -> None:
        self.code = code
        self.object_refs = tuple(sorted({str(ref) for ref in object_refs}))
        detail = ", ".join(self.object_refs)
        suffix = f" [{detail}]" if detail else ""
        super().__init__(f"{code}: {message}{suffix}")


class RoadmapLane(str, Enum):
    """The two independent gate lanes of the Universe OS roadmap."""

    PRE_KERNEL = "PreKernel"
    POST_BOOT = "PostBoot"


@dataclass(frozen=True, slots=True, kw_only=True)
class RoadmapWorkstream:
    """One gate workstream with separate fact and recommendation narratives."""

    id: StableId
    title: str
    lane: RoadmapLane
    depends_on: tuple[ReferenceId, ...] = ()
    parallel_group: str | None = None
    is_join: bool = False
    observed_fact: str = ""
    recommendation: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", StableId(self.id))
        if not isinstance(self.title, str) or not self.title.strip():
            raise ValueError("title must be a non-empty string")
        if not isinstance(self.lane, RoadmapLane):
            raise TypeError("lane must be a RoadmapLane")
        object.__setattr__(
            self,
            "depends_on",
            tuple(sorted({reference(dep) for dep in self.depends_on}, key=str)),
        )
        if self.parallel_group is not None and (
            not isinstance(self.parallel_group, str)
            or not self.parallel_group.strip()
        ):
            raise ValueError("parallel_group must be a non-empty string or None")
        if not isinstance(self.is_join, bool):
            raise TypeError("is_join must be a bool")
        for name in ("observed_fact", "recommendation"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise RoadmapError(
                    RMP_MISSING_NARRATIVE,
                    f"workstream must record a non-empty {name}",
                    (self.id,),
                )


_FACADE_MODULE = "tools.universe_os_gap_analysis.roadmap"
for _public_type in (RoadmapError, RoadmapLane, RoadmapWorkstream):
    bind_public_type(_public_type, _FACADE_MODULE)


__all__ = [
    "NON_AGGREGATE_STATEMENT",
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
]
