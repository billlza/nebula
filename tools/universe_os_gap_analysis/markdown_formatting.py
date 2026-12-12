"""Shared deterministic formatting helpers for narrative Markdown output."""

from __future__ import annotations

from typing import Iterable

from .catalog import NON_ADDITIVE_MATURITY_STATEMENT
from .models import (
    CapabilityDomain,
    EvidenceRecord,
    GapEntry,
    HardGate,
    LocationKind,
    SourceLocation,
)


ARTIFACT_NAME = "assessment.md"

NON_ADDITIVE_DISCLAIMER = (
    f"{NON_ADDITIVE_MATURITY_STATEMENT} A capability score measures demonstrated "
    "capability at the bound revision; it is **not** a progress indicator and "
    "**not** a schedule or effort estimate. A passing prerequisite gate proves "
    "only that named gate's scope."
)


def _gap_priority_key(gap: GapEntry) -> tuple[int, int, int, int, str]:
    """Strict lexicographic gap priority key (most urgent first).

    Mirrors :func:`tools.universe_os_gap_analysis.roadmap.gap_priority_key`: the
    four heterogeneous dimensions are compared independently (higher is more
    urgent), then the stable id breaks ties. They are never summed.
    """

    return (
        -int(gap.dependency_criticality),
        -int(gap.safety_impact),
        -int(gap.claim_risk),
        -int(gap.target_unblock_value),
        str(gap.id),
    )


def _dependency_ordered_gates(gates: Iterable[HardGate]) -> tuple[HardGate, ...]:
    """Return gates in a deterministic topological order (deps before dependents).

    Only intra-model dependency edges are honoured; references to gates absent
    from the model are ignored for ordering. Falls back to stable-id order for
    any gates left over (e.g. if a cycle somehow reached the renderer), so the
    renderer never raises on an unexpected graph.
    """

    nodes = {str(gate.id): gate for gate in gates}
    indegree: dict[str, int] = {gid: 0 for gid in nodes}
    dependents: dict[str, list[str]] = {gid: [] for gid in nodes}
    for gid, gate in nodes.items():
        for dep in gate.dependency_ids:
            dep_id = str(dep)
            if dep_id in nodes:
                indegree[gid] += 1
                dependents[dep_id].append(gid)

    ready = sorted(gid for gid, degree in indegree.items() if degree == 0)
    order: list[str] = []
    while ready:
        current = ready.pop(0)
        order.append(current)
        newly_ready: list[str] = []
        for dependent in sorted(dependents.get(current, ())):
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                newly_ready.append(dependent)
        if newly_ready:
            ready = sorted(ready + newly_ready)
    # Append any gates not emitted (defensive; a validated graph is acyclic).
    for gid in sorted(nodes):
        if gid not in order:
            order.append(gid)
    return tuple(nodes[gid] for gid in order)


def _citations_for(
    evidence_ids: Iterable[str],
    records_by_id: dict[str, EvidenceRecord],
    refs: set[str],
) -> str:
    """Render inline citations for a set of evidence ids, resolving path+anchor."""

    citations: list[str] = []
    for evidence_id in evidence_ids:
        key = str(evidence_id)
        refs.add(key)
        record = records_by_id.get(key)
        if record is not None:
            citations.append(f"[{key}: {_cite(record.source_path, record.location)}]")
        else:
            citations.append(f"[{key}]")
    return " ".join(citations)


def _cite(source_path: str, location: SourceLocation) -> str:
    """Render a repository-relative path plus its smallest stable anchor."""

    return f"`{source_path}` ({_location_label(location)})"


def _location_label(location: SourceLocation) -> str:
    """Render the smallest stable anchor label for a source location."""

    value = _inline(location.value)
    kind = location.kind
    if kind is LocationKind.LINE_RANGE:
        return f"lines {value}"
    if kind is LocationKind.HEADING:
        return f'heading "{value}"'
    if kind is LocationKind.SYMBOL:
        return f"symbol `{value}`"
    if kind is LocationKind.CASE_ID:
        return f"case {value}"
    if kind is LocationKind.MANIFEST_KEY:
        return f"manifest key `{value}`"
    if kind is LocationKind.WORKFLOW_JOB:
        return f"workflow job {value}"
    return value


def _reference_tokens(
    reference_ids: Iterable[str],
    refs: set[str],
    *,
    known: dict[str, CapabilityDomain] | None = None,
) -> str:
    """Render a comma-separated list of referenced ids, tracking them in ``refs``."""

    tokens: list[str] = []
    for reference_id in reference_ids:
        key = str(reference_id)
        refs.add(key)
        if known is not None and key in known:
            tokens.append(f"{known[key].name} ({key})")
        else:
            tokens.append(key)
    return ", ".join(tokens)


def _mermaid_label(value: str) -> str:
    """Make text safe for a Mermaid node label (no quotes/brackets/newlines)."""

    flattened = _inline(value)
    return (
        flattened.replace("\\", " ")
        .replace('"', "'")
        .replace("[", "(")
        .replace("]", ")")
    )


def _cell(value: str) -> str:
    """Make text safe for a Markdown table cell (escape pipes, flatten newlines)."""

    return _inline(value).replace("|", "\\|")


def _inline(value: str) -> str:
    """Flatten newlines so a value stays on one Markdown line."""

    return " ".join(str(value).split())


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.markdown_renderer"
for _legacy_helper in (
    _gap_priority_key,
    _dependency_ordered_gates,
    _citations_for,
    _cite,
    _location_label,
    _reference_tokens,
    _mermaid_label,
    _cell,
    _inline,
):
    _legacy_helper.__module__ = _PUBLIC_MODULE
