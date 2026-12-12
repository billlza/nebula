"""Build, validate, and query the deterministic roadmap DAG."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from .identifiers import ReferenceId, reference
from .public_api_compat import bind_public_function, bind_public_type
from .roadmap_catalog import CANONICAL_WORKSTREAMS
from .roadmap_types import (
    RMP_CYCLE,
    RMP_DUPLICATE_WORKSTREAM,
    RMP_ILLEGAL_JOIN,
    RMP_SELF_DEPENDENCY,
    RMP_UNKNOWN_DEPENDENCY,
    RMP_UNKNOWN_WORKSTREAM,
    RoadmapError,
    RoadmapLane,
    RoadmapWorkstream,
)


@dataclass(frozen=True, slots=True)
class ParallelRoadmap:
    """A validated, deterministic two-lane parallel roadmap."""

    workstreams: tuple[RoadmapWorkstream, ...]
    _by_id: Mapping[str, RoadmapWorkstream] = field(default_factory=dict)
    _dependents: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        streams = tuple(self.workstreams)
        if not all(isinstance(item, RoadmapWorkstream) for item in streams):
            raise TypeError("workstreams must contain RoadmapWorkstream values")
        object.__setattr__(
            self,
            "workstreams",
            tuple(sorted(streams, key=lambda item: str(item.id))),
        )

    def workstream(self, workstream_id: str) -> RoadmapWorkstream:
        key = str(workstream_id)
        if key not in self._by_id:
            raise RoadmapError(
                RMP_UNKNOWN_WORKSTREAM, "unknown workstream id", (key,)
            )
        return self._by_id[key]

    def lane(self, lane: RoadmapLane) -> tuple[RoadmapWorkstream, ...]:
        if not isinstance(lane, RoadmapLane):
            raise TypeError("lane must be a RoadmapLane")
        return tuple(item for item in self.workstreams if item.lane is lane)

    @property
    def pre_kernel(self) -> tuple[RoadmapWorkstream, ...]:
        return self.lane(RoadmapLane.PRE_KERNEL)

    @property
    def post_boot(self) -> tuple[RoadmapWorkstream, ...]:
        return self.lane(RoadmapLane.POST_BOOT)

    def parallel_branches(self) -> Mapping[str, tuple[str, ...]]:
        branches: dict[str, list[str]] = {}
        for item in self.workstreams:
            if item.parallel_group is not None:
                branches.setdefault(item.parallel_group, []).append(str(item.id))
        return {
            label: tuple(sorted(ids))
            for label, ids in sorted(branches.items())
        }

    @property
    def join_workstream_ids(self) -> tuple[str, ...]:
        return tuple(
            sorted(str(item.id) for item in self.workstreams if item.is_join)
        )

    def dependents_of(self, workstream_id: str) -> tuple[ReferenceId, ...]:
        key = str(workstream_id)
        if key not in self._by_id:
            raise RoadmapError(
                RMP_UNKNOWN_WORKSTREAM, "unknown workstream id", (key,)
            )
        return tuple(reference(dep) for dep in self._dependents.get(key, ()))

    def dependency_ordered_path(self) -> tuple[str, ...]:
        indegree = {
            str(item.id): len(item.depends_on) for item in self.workstreams
        }
        ready = sorted(
            workstream_id
            for workstream_id, degree in indegree.items()
            if degree == 0
        )
        order: list[str] = []
        while ready:
            current = ready.pop(0)
            order.append(current)
            newly_ready: list[str] = []
            for dependent in self._dependents.get(current, ()):
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    newly_ready.append(dependent)
            if newly_ready:
                ready = sorted(ready + newly_ready)
        return tuple(order)

    def gate_frontier(
        self, satisfied: Iterable[str] = ()
    ) -> tuple[ReferenceId, ...]:
        satisfied_ids = {str(workstream_id) for workstream_id in satisfied}
        unknown = satisfied_ids - set(self._by_id)
        if unknown:
            raise RoadmapError(
                RMP_UNKNOWN_WORKSTREAM,
                "unknown satisfied workstream id",
                unknown,
            )
        frontier: list[str] = []
        for item in self.workstreams:
            workstream_id = str(item.id)
            if workstream_id in satisfied_ids:
                continue
            if all(str(dep) in satisfied_ids for dep in item.depends_on):
                frontier.append(workstream_id)
        return tuple(reference(item) for item in sorted(frontier))

    def observed_facts(self) -> tuple[tuple[ReferenceId, str], ...]:
        return tuple(
            (reference(workstream_id), self._by_id[workstream_id].observed_fact)
            for workstream_id in self.dependency_ordered_path()
        )

    def recommendations(self) -> tuple[tuple[ReferenceId, str], ...]:
        return tuple(
            (
                reference(workstream_id),
                self._by_id[workstream_id].recommendation,
            )
            for workstream_id in self.dependency_ordered_path()
        )

    def __len__(self) -> int:
        return len(self.workstreams)


def build_parallel_roadmap(
    workstreams: Iterable[RoadmapWorkstream] | None = None,
) -> ParallelRoadmap:
    """Build a roadmap only after all structural checks pass."""

    streams = tuple(CANONICAL_WORKSTREAMS if workstreams is None else workstreams)
    for item in streams:
        if not isinstance(item, RoadmapWorkstream):
            raise TypeError("workstreams must contain RoadmapWorkstream values")

    by_id: dict[str, RoadmapWorkstream] = {}
    duplicates: set[str] = set()
    for item in streams:
        workstream_id = str(item.id)
        if workstream_id in by_id:
            duplicates.add(workstream_id)
        by_id[workstream_id] = item
    if duplicates:
        raise RoadmapError(
            RMP_DUPLICATE_WORKSTREAM, "duplicate workstream id", duplicates
        )

    dependents: dict[str, list[str]] = {
        workstream_id: [] for workstream_id in by_id
    }
    for item in streams:
        workstream_id = str(item.id)
        for dependency in item.depends_on:
            dependency_id = str(dependency)
            if dependency_id == workstream_id:
                raise RoadmapError(
                    RMP_SELF_DEPENDENCY,
                    "a workstream cannot depend on itself",
                    (workstream_id,),
                )
            if dependency_id not in by_id:
                raise RoadmapError(
                    RMP_UNKNOWN_DEPENDENCY,
                    "workstream depends on an unknown workstream",
                    (f"{workstream_id}->{dependency_id}",),
                )
            dependents[dependency_id].append(workstream_id)

    for item in streams:
        if item.is_join and len(item.depends_on) < 2:
            raise RoadmapError(
                RMP_ILLEGAL_JOIN,
                "a join workstream must converge at least two prerequisite branches",
                (str(item.id),),
            )

    _reject_cycles(by_id, {key: item.depends_on for key, item in by_id.items()})
    return ParallelRoadmap(
        workstreams=streams,
        _by_id=dict(by_id),
        _dependents={
            key: tuple(sorted(values)) for key, values in dependents.items()
        },
    )


def _reject_cycles(
    nodes: Mapping[str, RoadmapWorkstream],
    dependencies: Mapping[str, tuple[ReferenceId, ...]],
) -> None:
    white, gray, black = 0, 1, 2
    color: dict[str, int] = {workstream_id: white for workstream_id in nodes}

    def visit(node_id: str, stack: list[str]) -> None:
        color[node_id] = gray
        stack.append(node_id)
        for dependency in sorted(
            str(item) for item in dependencies.get(node_id, ())
        ):
            if color[dependency] == gray:
                cycle = stack[stack.index(dependency):] + [dependency]
                raise RoadmapError(
                    RMP_CYCLE, "dependency cycle detected", cycle
                )
            if color[dependency] == white:
                visit(dependency, stack)
        stack.pop()
        color[node_id] = black

    for workstream_id in sorted(nodes):
        if color[workstream_id] == white:
            visit(workstream_id, [])


_FACADE_MODULE = "tools.universe_os_gap_analysis.roadmap"
bind_public_type(ParallelRoadmap, _FACADE_MODULE)
bind_public_function(build_parallel_roadmap, _FACADE_MODULE)


__all__ = ["ParallelRoadmap", "build_parallel_roadmap"]
