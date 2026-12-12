"""Gap, gate, roadmap, conflict, and disclosure Markdown sections."""

from __future__ import annotations

from .markdown_formatting import (
    _cell,
    _dependency_ordered_gates,
    _gap_priority_key,
    _inline,
    _location_label,
    _mermaid_label,
    _reference_tokens,
)
from .models import AssessmentModel, CapabilityDomain, ExecutionState


def _gap_register(
    model: AssessmentModel,
    lines: list[str],
    refs: set[str],
    domains_by_id: dict[str, CapabilityDomain],
) -> None:
    lines.append("## 8. Gap Register")
    lines.append("")
    ordered = sorted(model.gaps, key=_gap_priority_key)
    lines.append("### Observed facts")
    lines.append("")
    if ordered:
        lines.append(
            "| Gap | Title | Primary | Secondary | Domains | Status | Target | "
            "Severity | Priority | Observed fact |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for gap in ordered:
            refs.add(str(gap.id))
            domains = _reference_tokens(gap.domain_ids, refs, known=domains_by_id)
            secondary = (
                ", ".join(item.value for item in gap.secondary_categories)
                if gap.secondary_categories
                else "(none)"
            )
            priority = (
                f"{gap.dependency_criticality}/{gap.safety_impact}/"
                f"{gap.claim_risk}/{gap.target_unblock_value}"
            )
            lines.append(
                f"| {gap.id} | {_cell(gap.title)} | {gap.primary_category.value} | "
                f"{_cell(secondary)} | {_cell(domains)} | {gap.current_status.value} | "
                f"{gap.target_level.value} | {gap.severity.value} | {priority} | "
                f"{_cell(gap.observed_fact)} |"
            )
        lines.append("")
        lines.append(
            "Priority is `dependency criticality / safety impact / claim risk / "
            "target-unblock value`, compared lexicographically then by stable id; "
            "the dimensions are never summed."
        )
    else:
        lines.append("No gaps were recorded.")
    lines.append("")
    lines.append("### Recommendations")
    lines.append("")
    if ordered:
        for gap in ordered:
            owner = _inline(gap.recommended_owner_area)
            acceptance = "; ".join(_inline(item) for item in gap.acceptance_evidence)
            lines.append(
                f"- **{gap.id}** (owner: {owner}): {_inline(gap.recommendation)} "
                f"Acceptance evidence: {acceptance}."
            )
    else:
        lines.append("- No gap recommendations were recorded.")
    lines.append("")


def _hard_gate_graph(
    model: AssessmentModel, lines: list[str], refs: set[str]
) -> None:
    lines.append("## 9. Hard-Gate Dependency Graph")
    lines.append("")
    lines.append(
        "Directed dependency DAG over Hard-Gates; an arrow `A --> B` means gate "
        "`B` depends on (is blocked by) gate `A`."
    )
    lines.append("")
    lines.append("```mermaid")
    lines.append("flowchart LR")
    if model.hard_gates:
        # Deterministic short node keys mapped from sorted gate ids.
        node_key = {
            str(gate.id): f"g{index}"
            for index, gate in enumerate(model.hard_gates)
        }
        for gate in model.hard_gates:
            refs.add(str(gate.id))
            key = node_key[str(gate.id)]
            label = _mermaid_label(f"{gate.id}: {gate.title}")
            lines.append(f'    {key}["{label}"]')
        for gate in model.hard_gates:
            dependent = node_key[str(gate.id)]
            for dependency_id in gate.dependency_ids:
                dep_key = node_key.get(str(dependency_id))
                if dep_key is not None:
                    lines.append(f"    {dep_key} --> {dependent}")
    else:
        lines.append("    empty[No Hard-Gates recorded]")
    lines.append("```")
    lines.append("")


def _prioritized_roadmap(
    model: AssessmentModel, lines: list[str], refs: set[str]
) -> None:
    lines.append("## 10. Prioritized Parallel Roadmap")
    lines.append("")
    lines.append(
        "The roadmap is a dependency frontier ordering of Hard-Gates, not a "
        "schedule. Independent workstreams are parallel branches that converge "
        "on explicit join gates."
    )
    lines.append("")
    ordered_gates = _dependency_ordered_gates(model.hard_gates)

    lines.append("### Observed facts")
    lines.append("")
    if ordered_gates:
        lines.append(
            "| Order | Gate | Target | Status | Maturity | Branch | Join gates | "
            "Depends on |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
        for index, gate in enumerate(ordered_gates):
            refs.add(str(gate.id))
            branch = gate.parallel_branch if gate.parallel_branch else "(none)"
            joins = _reference_tokens(gate.join_gate_ids, refs) or "(none)"
            depends = _reference_tokens(gate.dependency_ids, refs) or "(none)"
            lines.append(
                f"| {index} | {gate.id} | {gate.target_level.value} | "
                f"{gate.status.value} | {int(gate.maturity_score)} | "
                f"{_cell(branch)} | {_cell(joins)} | {_cell(depends)} |"
            )
    else:
        lines.append("No Hard-Gates were recorded.")
    lines.append("")

    lines.append("### Recommendations")
    lines.append("")
    if ordered_gates:
        for gate in ordered_gates:
            owner = _inline(gate.owner_area)
            acceptance = "; ".join(_inline(item) for item in gate.acceptance_evidence)
            lines.append(
                f"- **{gate.id}** (owner: {owner}, target {gate.target_level.value}): "
                f"satisfy {_inline(gate.title)}. Acceptance evidence: {acceptance}."
            )
    else:
        lines.append("- No Hard-Gate recommendations were recorded.")
    lines.append("")


def _evidence_conflicts(
    model: AssessmentModel, lines: list[str], refs: set[str]
) -> None:
    lines.append("## 11. Evidence Conflicts")
    lines.append("")
    if model.conflicts:
        lines.append(
            "Conflicts are recorded losslessly with no inferred winner; every "
            "conflict forces low confidence."
        )
        lines.append("")
        for conflict in model.conflicts:
            refs.add(str(conflict.id))
            members = _reference_tokens(conflict.evidence_ids, refs)
            values = ", ".join(_inline(item) for item in conflict.incompatible_values)
            locations = "; ".join(
                _location_label(location) for location in conflict.locations
            )
            blocking = "blocking" if conflict.blocking else "non-blocking"
            lines.append(
                f"- **{conflict.id}** ({blocking}, claim `{_inline(conflict.claim_key)}`): "
                f"records {members}; incompatible values: {values}; "
                f"locations: {locations}; winner: none."
            )
    else:
        lines.append("No evidence conflicts were recorded.")
    lines.append("")


def _trust_assumptions(model: AssessmentModel, lines: list[str]) -> None:
    lines.append("## 12. Trust Assumptions")
    lines.append("")
    if model.assumptions:
        for assumption in model.assumptions:
            lines.append(f"- {_inline(assumption)}")
    else:
        lines.append("No trust assumptions were recorded.")
    lines.append("")


def _non_claims(model: AssessmentModel, lines: list[str]) -> None:
    lines.append("## 13. Non-Claims")
    lines.append("")
    lines.append(
        "These capabilities are explicitly **not** claimed; they persist until a "
        "corresponding accepted gate exists."
    )
    lines.append("")
    if model.non_claims:
        for non_claim in model.non_claims:
            lines.append(f"- {_inline(non_claim)}")
    else:
        lines.append("No non-claims were recorded.")
    lines.append("")


def _unvalidated_evidence(
    model: AssessmentModel, lines: list[str], refs: set[str]
) -> None:
    lines.append("## 14. Unvalidated / Unexecuted Evidence")
    lines.append("")
    lines.append(
        "Sources inspected but not validated by execution at the bound revision. "
        "An unexecuted source is disclosed here and never presented as a passing "
        "result."
    )
    lines.append("")
    unvalidated = [
        entry
        for entry in model.source_inventory
        if entry.execution_state is not ExecutionState.VALIDATED
    ]
    if unvalidated:
        lines.append("| Entry | Path | Execution state | Detail |")
        lines.append("| --- | --- | --- | --- |")
        for entry in unvalidated:
            refs.add(str(entry.id))
            detail = _inline(entry.execution_detail) if entry.execution_detail else "(none)"
            lines.append(
                f"| {entry.id} | `{entry.path}` | {entry.execution_state.value} | "
                f"{_cell(detail)} |"
            )
    else:
        lines.append("All inspected sources were validated by execution.")
    lines.append("")


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.markdown_renderer"
for _section_renderer in (
    _gap_register,
    _hard_gate_graph,
    _prioritized_roadmap,
    _evidence_conflicts,
    _trust_assumptions,
    _non_claims,
    _unvalidated_evidence,
):
    _section_renderer.__module__ = _PUBLIC_MODULE
