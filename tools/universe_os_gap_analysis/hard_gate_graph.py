"""Hard-Gate dependency graph builder and pre-maturity validation (Task 8.1).

This module builds a validated Hard-Gate dependency graph and performs every
structural check *before* any maturity computation happens. It fails closed with
a ``GRF-*`` code on any of the following (Requirements 3.4, 3.5, 12.7):

* an edge referencing an **unknown node**;
* a **duplicate edge** (the same dependency appearing twice for one dependent);
* a **self edge** (a gate depending on itself);
* a **missing or out-of-range gate score** (0..5);
* a **cycle** in the dependency graph; and
* an **illegal branch/join** (a declared join that is not an actual convergence
  point, a join reference to an unknown or self node, or a parallel branch that
  never declares an explicit join gate).

Once validated, the graph exposes a read-only API for the Maturity Assessor
(Task 8.2) and target-achievement logic (Task 8.3):

* only **blocking** edges participate in capping, and *every* edge carries a
  human-readable **cap rationale** (Requirement 3.4);
* explicit **parallel branches** and **join gates** are reported (Requirement 12.7);
* the **unmet-gate frontier** and a **dependency-ordered path** are available for
  the capability matrix and roadmap (Requirement 3.3).

This module implements *neither* maturity capping (Task 8.2) nor target
achievement (Task 8.3); it only produces the validated graph they consume. It
does not mutate evidence, upgrade a status, or edit any evaluator module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

from .hard_gate_graph_types import (
    GRF_CYCLE,
    GRF_DUPLICATE_EDGE,
    GRF_DUPLICATE_NODE,
    GRF_ILLEGAL_BRANCH,
    GRF_ILLEGAL_JOIN,
    GRF_MISSING_RATIONALE,
    GRF_MISSING_SCORE,
    GRF_SCORE_RANGE,
    GRF_SELF_EDGE,
    GRF_UNKNOWN_NODE,
    GateDependencyEdge,
    GateEdge,
    HardGateGraph,
    HardGateGraphError,
)
from .identifiers import ReferenceId, reference
from .models import HardGate, MaturityScore

# Preserve the historical wildcard imports of this module.
__all__ = [
    "GRF_CYCLE", "GRF_DUPLICATE_EDGE", "GRF_DUPLICATE_NODE", "GRF_ILLEGAL_BRANCH",
    "GRF_ILLEGAL_JOIN", "GRF_MISSING_RATIONALE", "GRF_MISSING_SCORE", "GRF_SCORE_RANGE",
    "GRF_SELF_EDGE", "GRF_UNKNOWN_NODE", "GateDependencyEdge", "GateEdge", "HardGate",
    "HardGateGraph", "HardGateGraphError", "Iterable", "Mapping", "MaturityScore",
    "ReferenceId", "annotations", "build_hard_gate_graph", "dataclass", "field",
    "reference",
]

# --------------------------------------------------------------------------- #
# GRF-* error codes (fail closed before maturity is computed).                #
# --------------------------------------------------------------------------- #
_MIN_SCORE = int(MaturityScore.ABSENT)
_MAX_SCORE = int(MaturityScore.MATURE_INDEPENDENT_ECOSYSTEM)


def _default_cap_rationale(dependent: HardGate, dependency: HardGate) -> str:
    return (
        f"{dependent.title} cannot exceed the maturity of its blocking dependency "
        f"{dependency.title} ({dependency.id}); this edge participates in capping."
    )


def _resolve_score(
    gate: HardGate, gate_scores: Mapping[str, int] | None
) -> MaturityScore:
    gate_id = str(gate.id)
    if gate_scores is None:
        raw: int = int(gate.maturity_score)
    else:
        if gate_id not in gate_scores:
            raise HardGateGraphError(
                GRF_MISSING_SCORE,
                "hard gate has no maturity score before capping",
                (gate_id,),
            )
        candidate = gate_scores[gate_id]
        if isinstance(candidate, bool) or not isinstance(candidate, int):
            raise HardGateGraphError(
                GRF_SCORE_RANGE,
                "gate score must be an integer from 0 through 5",
                (gate_id,),
            )
        raw = candidate
    if raw < _MIN_SCORE or raw > _MAX_SCORE:
        raise HardGateGraphError(
            GRF_SCORE_RANGE,
            f"gate score {raw} is outside the 0..5 maturity range",
            (gate_id,),
        )
    return MaturityScore(raw)


def build_hard_gate_graph(
    gates: Iterable[HardGate],
    *,
    edges: Iterable[GateDependencyEdge] | None = None,
    gate_scores: Mapping[str, int] | None = None,
) -> HardGateGraph:
    """Build and fully validate a Hard-Gate dependency graph.

    All ``GRF-*`` validation runs before returning, so no maturity capping (Task
    8.2) or target achievement (Task 8.3) can proceed on an invalid graph.

    Args:
        gates: the Hard-Gate nodes.
        edges: optional explicit dependency edges. When omitted, edges are
            derived from each gate's ``dependency_ids`` as *blocking* edges with
            a generated cap rationale.
        gate_scores: optional override of per-gate maturity scores keyed by gate
            id. When omitted, scores come from each gate's ``maturity_score``.

    Raises:
        HardGateGraphError: on any structural problem, with a ``GRF-*`` code.
    """

    node_list = tuple(gates)
    for node in node_list:
        if not isinstance(node, HardGate):
            raise TypeError("gates must contain HardGate values")

    # 1) Unique nodes.
    seen_ids: set[str] = set()
    duplicate_ids: set[str] = set()
    for node in node_list:
        gid = str(node.id)
        if gid in seen_ids:
            duplicate_ids.add(gid)
        seen_ids.add(gid)
    if duplicate_ids:
        raise HardGateGraphError(
            GRF_DUPLICATE_NODE, "duplicate hard gate ids", duplicate_ids
        )
    nodes: dict[str, HardGate] = {str(node.id): node for node in node_list}

    # 2) Scores present and in range (before any capping).
    if gate_scores is not None:
        unknown_scores = {str(k) for k in gate_scores} - set(nodes)
        if unknown_scores:
            raise HardGateGraphError(
                GRF_UNKNOWN_NODE,
                "gate score provided for unknown gate id",
                unknown_scores,
            )
    scores: dict[str, MaturityScore] = {
        gid: _resolve_score(node, gate_scores) for gid, node in nodes.items()
    }

    # 3) Edges: unknown node, self edge, duplicate edge, missing rationale.
    if edges is None:
        raw_edges: list[GateDependencyEdge] = []
        for node in node_list:
            dependent = str(node.id)
            for dep in node.dependency_ids:
                dependency = str(dep)
                rationale = ""
                if dependency in nodes:
                    rationale = _default_cap_rationale(node, nodes[dependency])
                raw_edges.append(
                    GateDependencyEdge(
                        dependent_id=dependent,
                        dependency_id=dependency,
                        blocking=True,
                        cap_rationale=rationale,
                    )
                )
    else:
        raw_edges = list(edges)
        for raw in raw_edges:
            if not isinstance(raw, GateDependencyEdge):
                raise TypeError("edges must contain GateDependencyEdge values")

    validated_edges: list[GateEdge] = []
    edge_keys: set[tuple[str, str]] = set()
    for raw in raw_edges:
        dependent = raw.dependent_id
        dependency = raw.dependency_id
        if dependent not in nodes:
            raise HardGateGraphError(
                GRF_UNKNOWN_NODE, "edge references unknown dependent gate", (dependent,)
            )
        if dependency not in nodes:
            raise HardGateGraphError(
                GRF_UNKNOWN_NODE, "edge references unknown dependency gate", (dependency,)
            )
        if dependent == dependency:
            raise HardGateGraphError(
                GRF_SELF_EDGE, "a gate cannot depend on itself", (dependent,)
            )
        key = (dependent, dependency)
        if key in edge_keys:
            raise HardGateGraphError(
                GRF_DUPLICATE_EDGE,
                "duplicate dependency edge",
                (f"{dependent}->{dependency}",),
            )
        edge_keys.add(key)
        if not raw.cap_rationale.strip():
            raise HardGateGraphError(
                GRF_MISSING_RATIONALE,
                "every dependency edge must carry a cap rationale",
                (f"{dependent}->{dependency}",),
            )
        validated_edges.append(
            GateEdge(
                dependent_id=dependent,
                dependency_id=dependency,
                blocking=raw.blocking,
                cap_rationale=raw.cap_rationale,
            )
        )

    # Build adjacency (sorted, deterministic).
    dependencies: dict[str, list[str]] = {gid: [] for gid in nodes}
    dependents: dict[str, list[str]] = {gid: [] for gid in nodes}
    edge_by_key: dict[tuple[str, str], GateEdge] = {}
    for validated in validated_edges:
        dependent = str(validated.dependent_id)
        dependency = str(validated.dependency_id)
        dependencies[dependent].append(dependency)
        dependents[dependency].append(dependent)
        edge_by_key[validated.key] = validated

    # 4) Illegal branch/join validation (Requirement 12.7).
    _validate_branches_and_joins(nodes, edge_by_key)

    # 5) Cycle detection (must precede any capping).
    _reject_cycles(nodes, dependencies)

    return HardGateGraph(
        nodes=dict(nodes),
        edges=tuple(sorted(validated_edges, key=lambda item: item.key)),
        scores=dict(scores),
        _dependents={gid: tuple(sorted(vals)) for gid, vals in dependents.items()},
        _dependencies={gid: tuple(sorted(vals)) for gid, vals in dependencies.items()},
        _edge_by_key=dict(edge_by_key),
    )


def _validate_branches_and_joins(
    nodes: Mapping[str, HardGate],
    edge_by_key: Mapping[tuple[str, str], GateEdge],
) -> None:
    """Reject illegal branch/join structure before maturity is computed."""

    # Count incoming dependency edges per gate (a join must converge 2+ inputs).
    indegree: dict[str, int] = {gid: 0 for gid in nodes}
    for dependent, _dependency in edge_by_key:
        indegree[dependent] += 1

    declared_joins: set[str] = set()
    for gate_id, gate in nodes.items():
        for join_ref in gate.join_gate_ids:
            join_id = str(join_ref)
            declared_joins.add(join_id)
            if join_id not in nodes:
                raise HardGateGraphError(
                    GRF_ILLEGAL_JOIN,
                    "join gate references an unknown node",
                    (gate_id, join_id),
                )
            if join_id == gate_id:
                raise HardGateGraphError(
                    GRF_ILLEGAL_JOIN, "a gate cannot join itself", (gate_id,)
                )
            # The declaring gate must be an actual dependency of the join gate.
            if (join_id, gate_id) not in edge_by_key:
                raise HardGateGraphError(
                    GRF_ILLEGAL_JOIN,
                    "join gate must depend on the gate that declares it",
                    (gate_id, join_id),
                )

    # A declared join must be a genuine convergence point (2+ dependencies).
    for join_id in sorted(declared_joins):
        if indegree.get(join_id, 0) < 2:
            raise HardGateGraphError(
                GRF_ILLEGAL_JOIN,
                "a join gate must converge at least two dependency edges",
                (join_id,),
            )

    # Every parallel branch must declare an explicit join gate (Requirement 12.7).
    branch_members: dict[str, list[str]] = {}
    for gate_id, gate in nodes.items():
        if gate.parallel_branch is not None:
            branch_members.setdefault(gate.parallel_branch, []).append(gate_id)
    for label, members in sorted(branch_members.items()):
        if not any(nodes[member].join_gate_ids for member in members):
            raise HardGateGraphError(
                GRF_ILLEGAL_BRANCH,
                f"parallel branch {label!r} declares no explicit join gate",
                members,
            )


def _reject_cycles(
    nodes: Mapping[str, HardGate], dependencies: Mapping[str, list[str]]
) -> None:
    """Fail closed with ``GRF-CYCLE`` if the dependency graph is not a DAG."""

    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {gid: WHITE for gid in nodes}

    def visit(node_id: str, stack: list[str]) -> None:
        color[node_id] = GRAY
        stack.append(node_id)
        for dependency in sorted(dependencies.get(node_id, ())):
            if color[dependency] == GRAY:
                cycle = stack[stack.index(dependency):] + [dependency]
                raise HardGateGraphError(
                    GRF_CYCLE, "dependency cycle detected", cycle
                )
            if color[dependency] == WHITE:
                visit(dependency, stack)
        stack.pop()
        color[node_id] = BLACK

    for gate_id in sorted(nodes):
        if color[gate_id] == WHITE:
            visit(gate_id, [])
