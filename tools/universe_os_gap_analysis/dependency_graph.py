"""Deterministic dependency-graph primitives shared by validation boundaries."""

from __future__ import annotations

import heapq
from collections.abc import Iterable, Iterator, Mapping


def dependency_cycle(graph: Mapping[str, Iterable[str]]) -> tuple[str, ...]:
    """Return the first cycle in root and dependency order, or an empty tuple."""

    # The first iterator supplies sorted roots. Each descent suspends the
    # parent iterator, preserving the declared order even for one-shot inputs.
    cursors: list[Iterator[str]] = [iter(sorted(graph))]
    path: list[str] = []
    # An active node maps to its index on the path, a completed one to None.
    positions: dict[str, int | None] = {}
    while cursors:
        for child in cursors[-1]:
            if child in positions:
                start = positions[child]
                if start is not None:
                    return (*path[start:], child)
                continue
            positions[child] = len(path)
            path.append(child)
            cursors.append(iter(graph[child]))
            break
        else:
            cursors.pop()
            if path:
                positions[path.pop()] = None
    return ()


def _dependency_order(
    indegree: dict[str, int], dependents: Mapping[str, Iterable[str]]
) -> list[str]:
    """Consume fresh indegrees and emit the smallest ready ID at each step.

    Validated DAGs emit all nodes. The Markdown renderer also accepts partial
    models and handles unresolved nodes after the sortable prefix.
    """

    ready = [node for node, degree in indegree.items() if degree == 0]
    heapq.heapify(ready)
    order: list[str] = []
    while ready:
        node = heapq.heappop(ready)
        order.append(node)
        for dependent in dependents.get(node, ()):
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                heapq.heappush(ready, dependent)
    return order


__all__ = ["dependency_cycle"]
