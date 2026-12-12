"""Deterministic dependency-graph primitives shared by validation boundaries."""

from __future__ import annotations

from collections.abc import Iterable, Mapping


def dependency_cycle(graph: Mapping[str, Iterable[str]]) -> tuple[str, ...]:
    """Return the first deterministic dependency cycle, or an empty tuple."""

    visiting: set[str] = set()
    visited: set[str] = set()
    stack: list[str] = []

    def visit(node: str) -> tuple[str, ...]:
        if node in visiting:
            start = stack.index(node)
            return tuple([*stack[start:], node])
        if node in visited:
            return ()
        visiting.add(node)
        stack.append(node)
        for dependency in graph[node]:
            cycle = visit(dependency)
            if cycle:
                return cycle
        stack.pop()
        visiting.remove(node)
        visited.add(node)
        return ()

    for node in sorted(graph):
        cycle = visit(node)
        if cycle:
            return cycle
    return ()


__all__ = ["dependency_cycle"]
