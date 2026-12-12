"""Read-only types and error vocabulary for the hard-gate dependency graph.

The graph builder lives in :mod:`hard_gate_graph`; keeping the immutable graph
model here prevents structural validation and query behavior from growing into
one oversized module.  Public callers continue to import these names from the
original facade.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

from .identifiers import ReferenceId, reference
from .models import HardGate, MaturityScore
from .public_api_compat import bind_public_type


_PUBLIC_MODULE = f"{__package__}.hard_gate_graph"


GRF_DUPLICATE_NODE = "GRF-DUPLICATE-NODE"
GRF_UNKNOWN_NODE = "GRF-UNKNOWN-NODE"
GRF_SELF_EDGE = "GRF-SELF-EDGE"
GRF_DUPLICATE_EDGE = "GRF-DUPLICATE-EDGE"
GRF_MISSING_RATIONALE = "GRF-MISSING-RATIONALE"
GRF_MISSING_SCORE = "GRF-MISSING-SCORE"
GRF_SCORE_RANGE = "GRF-SCORE-RANGE"
GRF_CYCLE = "GRF-CYCLE"
GRF_ILLEGAL_JOIN = "GRF-ILLEGAL-JOIN"
GRF_ILLEGAL_BRANCH = "GRF-ILLEGAL-BRANCH"


class HardGateGraphError(ValueError):
    """A fail-closed graph validation error carrying a ``GRF-*`` code and refs."""

    def __init__(self, code: str, message: str, object_refs: Iterable[str] = ()) -> None:
        self.code = code
        self.object_refs = tuple(sorted({str(ref) for ref in object_refs}))
        detail = f", ".join(self.object_refs)
        suffix = f" [{detail}]" if detail else ""
        super().__init__(f"{code}: {message}{suffix}")


@dataclass(frozen=True, slots=True, kw_only=True)
class GateDependencyEdge:
    """A raw dependency edge: ``dependent_id`` depends on ``dependency_id``."""

    dependent_id: str
    dependency_id: str
    blocking: bool = True
    cap_rationale: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.dependent_id, str) or not self.dependent_id:
            raise TypeError("dependent_id must be a non-empty string")
        if not isinstance(self.dependency_id, str) or not self.dependency_id:
            raise TypeError("dependency_id must be a non-empty string")
        if not isinstance(self.blocking, bool):
            raise TypeError("blocking must be a bool")
        if not isinstance(self.cap_rationale, str):
            raise TypeError("cap_rationale must be a string")


@dataclass(frozen=True, slots=True, kw_only=True)
class GateEdge:
    """A validated dependency edge with a mandatory, non-empty rationale."""

    dependent_id: ReferenceId
    dependency_id: ReferenceId
    blocking: bool
    cap_rationale: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "dependent_id", reference(self.dependent_id))
        object.__setattr__(self, "dependency_id", reference(self.dependency_id))
        if not isinstance(self.blocking, bool):
            raise TypeError("blocking must be a bool")
        if not isinstance(self.cap_rationale, str) or not self.cap_rationale.strip():
            raise ValueError("cap_rationale must be a non-empty string")

    @property
    def key(self) -> tuple[str, str]:
        return (str(self.dependent_id), str(self.dependency_id))


@dataclass(frozen=True, slots=True)
class HardGateGraph:
    """A validated, immutable-query hard-gate dependency graph."""

    nodes: Mapping[str, HardGate]
    edges: tuple[GateEdge, ...]
    scores: Mapping[str, MaturityScore]
    _dependents: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    _dependencies: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    _edge_by_key: Mapping[tuple[str, str], GateEdge] = field(default_factory=dict)

    @property
    def gate_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self.nodes))

    def gate(self, gate_id: str) -> HardGate:
        return self.nodes[str(gate_id)]

    def score_of(self, gate_id: str) -> MaturityScore:
        return self.scores[str(gate_id)]

    def dependencies_of(
        self, gate_id: str, *, blocking_only: bool = False
    ) -> tuple[ReferenceId, ...]:
        """Return the prerequisite gate ids for ``gate_id``."""

        key = str(gate_id)
        if key not in self.nodes:
            raise KeyError(f"unknown gate id: {gate_id!r}")
        dependencies = self._dependencies.get(key, ())
        if blocking_only:
            dependencies = tuple(
                dependency
                for dependency in dependencies
                if self._edge_by_key[(key, dependency)].blocking
            )
        return tuple(reference(dependency) for dependency in dependencies)

    def blocking_dependencies_of(self, gate_id: str) -> tuple[ReferenceId, ...]:
        return self.dependencies_of(gate_id, blocking_only=True)

    def dependents_of(self, gate_id: str) -> tuple[ReferenceId, ...]:
        key = str(gate_id)
        if key not in self.nodes:
            raise KeyError(f"unknown gate id: {gate_id!r}")
        return tuple(reference(value) for value in self._dependents.get(key, ()))

    def cap_rationale(self, dependent_id: str, dependency_id: str) -> str:
        return self._edge_by_key[(str(dependent_id), str(dependency_id))].cap_rationale

    def edge(self, dependent_id: str, dependency_id: str) -> GateEdge:
        return self._edge_by_key[(str(dependent_id), str(dependency_id))]

    @property
    def parallel_branches(self) -> Mapping[str, tuple[str, ...]]:
        """Return ``branch label -> sorted gate ids`` for declared branches."""

        branches: dict[str, list[str]] = {}
        for gate_id in sorted(self.nodes):
            label = self.nodes[gate_id].parallel_branch
            if label is not None:
                branches.setdefault(label, []).append(gate_id)
        return {
            label: tuple(sorted(gate_ids))
            for label, gate_ids in sorted(branches.items())
        }

    @property
    def join_gate_ids(self) -> tuple[str, ...]:
        joins = {
            str(join_id)
            for gate in self.nodes.values()
            for join_id in gate.join_gate_ids
        }
        return tuple(sorted(joins))

    def is_join_gate(self, gate_id: str) -> bool:
        return str(gate_id) in set(self.join_gate_ids)

    def branch_of(self, gate_id: str) -> str | None:
        return self.nodes[str(gate_id)].parallel_branch

    def dependency_ordered_path(self) -> tuple[str, ...]:
        """Return a deterministic topological order, dependencies first."""

        indegree = {
            gate_id: len(self._dependencies.get(gate_id, ()))
            for gate_id in self.nodes
        }
        ready = sorted(gate_id for gate_id, degree in indegree.items() if degree == 0)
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

    def unmet_gate_frontier(
        self, satisfied: Iterable[str] = ()
    ) -> tuple[ReferenceId, ...]:
        """Return unmet gates whose dependencies are all satisfied."""

        satisfied_ids = {str(gate_id) for gate_id in satisfied}
        unknown = satisfied_ids - set(self.nodes)
        if unknown:
            raise KeyError(f"unknown satisfied gate ids: {sorted(unknown)}")
        frontier = [
            gate_id
            for gate_id in self.nodes
            if gate_id not in satisfied_ids
            and all(
                dependency in satisfied_ids
                for dependency in self._dependencies.get(gate_id, ())
            )
        ]
        return tuple(reference(gate_id) for gate_id in sorted(frontier))


for _public_type in (
    HardGateGraphError,
    GateDependencyEdge,
    GateEdge,
    HardGateGraph,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)
