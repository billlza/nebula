"""Core narrative sections from executive conclusion through capability matrix."""

from __future__ import annotations

from .catalog import MATURITY_RUBRIC, TARGET_LEVEL_DEFINITIONS, UNIVERSE_OS_DEFINITION
from .markdown_formatting import (
    NON_ADDITIVE_DISCLAIMER,
    _cell,
    _citations_for,
    _cite,
    _inline,
    _reference_tokens,
)
from .models import (
    AssessmentModel,
    CapabilityDomain,
    EvidenceRecord,
    EvidenceStatus,
)


def _executive_conclusion(
    model: AssessmentModel,
    lines: list[str],
    refs: set[str],
    records_by_id: dict[str, EvidenceRecord],
) -> None:
    lines.append("## 1. Executive Conclusion")
    lines.append("")
    lines.append("### Observed facts")
    lines.append("")
    if model.observed_conclusions:
        for conclusion in model.observed_conclusions:
            refs.add(str(conclusion.id))
            citations = _citations_for(conclusion.evidence_ids, records_by_id, refs)
            suffix = f" {citations}" if citations else ""
            lines.append(f"- {_inline(conclusion.text)}{suffix}")
    else:
        lines.append("- No observed conclusions were recorded.")
    lines.append("")
    lines.append("### Recommendations")
    lines.append("")
    if model.recommendations:
        for recommendation in model.recommendations:
            refs.add(str(recommendation.id))
            gap_refs = _reference_tokens(recommendation.related_gap_ids, refs)
            suffix = f" (related gaps: {gap_refs})" if gap_refs else ""
            lines.append(f"- {_inline(recommendation.text)}{suffix}")
    else:
        lines.append("- No recommendations were recorded.")
    lines.append("")


def _assessment_revision(
    model: AssessmentModel, lines: list[str], refs: set[str]
) -> None:
    revision = model.revision
    refs.add(str(revision.repository_root_id))
    lines.append("## 2. Assessment Revision")
    lines.append("")
    lines.append(
        "The three evidence axes below are distinct and must never be "
        "substituted for one another."
    )
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("| --- | --- |")
    rows = (
        ("Repository root", str(revision.repository_root_id)),
        ("Schema version", revision.schema_version),
        ("Commit", revision.commit_id),
        ("Branch", revision.branch),
        ("Version", revision.version),
        ("Describe", revision.describe),
        ("Tags", ", ".join(revision.tags) if revision.tags else "(none)"),
        ("Worktree clean", "yes" if revision.worktree_clean else "no"),
        ("Assessed at (UTC)", revision.assessed_at_utc.isoformat()),
        ("Fingerprint algorithm", revision.fingerprint_algorithm),
        ("Worktree fingerprint", revision.worktree_fingerprint),
        ("Tracked diff hash", revision.tracked_diff_hash),
        ("Untracked path-set hash", revision.untracked_path_set_hash),
    )
    for label, value in rows:
        lines.append(f"| {label} | {_cell(value)} |")
    lines.append("")
    axes = revision.evidence_axes
    if axes is not None:
        lines.append(
            f"- **Tagged release axis:** describe `{_inline(axes.tagged_release.describe)}`, "
            f"{len(axes.tagged_release.tags)} tag(s); proves only the tagged release scope."
        )
        lines.append(
            f"- **Committed revision axis:** commit `{axes.committed_revision.commit_id}` "
            f"on branch `{axes.committed_revision.branch}`; immutable committed content only."
        )
        clean = "clean" if axes.current_worktree.worktree_clean else "dirty"
        lines.append(
            f"- **Current worktree axis:** based on commit "
            f"`{axes.current_worktree.base_commit_id}`, worktree {clean}; used for this "
            "observation and never rendered as tagged-release fact."
        )
    if revision.excluded_paths:
        lines.append("")
        lines.append("Excluded paths (never product source):")
        for excluded in revision.excluded_paths:
            lines.append(
                f"- `{excluded.path}` -- {_inline(excluded.reason)} "
                f"(rule {excluded.rule_version})"
            )
    lines.append("")


def _source_inventory(
    model: AssessmentModel, lines: list[str], refs: set[str]
) -> None:
    lines.append("## 3. Source Inventory")
    lines.append("")
    if model.source_inventory:
        lines.append(
            "| Entry | Category | Path | Origin | Inspected | Execution | Anchors |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for entry in model.source_inventory:
            refs.add(str(entry.id))
            anchors = ", ".join(entry.stable_anchors) if entry.stable_anchors else "(none)"
            lines.append(
                f"| {entry.id} | {entry.category.value} | `{entry.path}` | "
                f"{entry.revision_origin.value} | "
                f"{'yes' if entry.inspected else 'no'} | "
                f"{entry.execution_state.value} | {_cell(anchors)} |"
            )
    else:
        lines.append("No source inventory entries were recorded.")
    lines.append("")


def _current_baseline(
    model: AssessmentModel, lines: list[str], refs: set[str]
) -> None:
    lines.append("## 4. Current Baseline")
    lines.append("")
    lines.append(
        "Each accepted claim carries exactly one evidence status. Statuses are "
        "grouped below; every claim cites a repository-relative path and its "
        "smallest stable anchor."
    )
    lines.append("")
    by_status: dict[EvidenceStatus, list[EvidenceRecord]] = {}
    for record in model.evidence_records:
        by_status.setdefault(record.status, []).append(record)
    if not model.evidence_records:
        lines.append("No evidence records were recorded.")
        lines.append("")
        return
    for status in EvidenceStatus:
        records = by_status.get(status)
        if not records:
            continue
        lines.append(f"### {status.value}")
        lines.append("")
        for record in records:
            refs.add(str(record.id))
            citation = _cite(record.source_path, record.location)
            lines.append(
                f"- **{record.id}** ({record.evidence_kind.value}, "
                f"confidence {record.confidence.value}): {_inline(record.claim)} "
                f"-- {citation}"
            )
        lines.append("")


def _target_model(model: AssessmentModel, lines: list[str]) -> None:
    lines.append("## 5. Target Model (T0-T5)")
    lines.append("")
    lines.append(
        f"**Universe OS.** {UNIVERSE_OS_DEFINITION} The six target levels are "
        "strictly ordered; hosted adjacency (T0) never counts as OS substrate "
        "completion."
    )
    lines.append("")
    present = set(model.target_levels)
    lines.append("| Level | Title | Boundary | Definition |")
    lines.append("| --- | --- | --- | --- |")
    for definition in TARGET_LEVEL_DEFINITIONS:
        marker = "" if definition.level in present else " (absent)"
        lines.append(
            f"| {definition.level.value}{marker} | {definition.title} | "
            f"{definition.boundary.value} | {_cell(definition.definition)} |"
        )
    lines.append("")


def _maturity_rubric(lines: list[str]) -> None:
    lines.append("## 6. Maturity Rubric")
    lines.append("")
    lines.append("| Score | Meaning |")
    lines.append("| --- | --- |")
    for entry in MATURITY_RUBRIC:
        lines.append(f"| {int(entry.score)} | {_cell(entry.meaning)} |")
    lines.append("")
    lines.append(f"> {NON_ADDITIVE_DISCLAIMER}")
    lines.append("")


def _capability_matrix(
    model: AssessmentModel,
    lines: list[str],
    refs: set[str],
    domains_by_id: dict[str, CapabilityDomain],
) -> None:
    lines.append("## 7. Capability Matrix")
    lines.append("")
    lines.append(
        "One row per capability domain. Scores are ordinal 0-5 and non-additive."
    )
    lines.append("")
    lines.append(
        "| Domain | Target | Raw | Effective | Confidence | Status | "
        "Evidence | Next Hard-Gate |"
    )
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    if model.assessments:
        for assessment in model.assessments:
            domain_id = str(assessment.domain_id)
            refs.add(domain_id)
            domain = domains_by_id.get(domain_id)
            name = domain.name if domain is not None else domain_id
            target = domain.target_level.value if domain is not None else "?"
            evidence = _reference_tokens(assessment.evidence_ids, refs) or "(none)"
            next_gate = str(assessment.next_hard_gate_id)
            refs.add(next_gate)
            lines.append(
                f"| {_cell(name)} ({domain_id}) | {target} | "
                f"{int(assessment.raw_score)} | {int(assessment.effective_score)} | "
                f"{assessment.confidence.value} | {assessment.evidence_status.value} | "
                f"{_cell(evidence)} | {next_gate} |"
            )
    else:
        lines.append("| (no assessments recorded) | | | | | | | |")
    lines.append("")


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.markdown_renderer"
for _section_renderer in (
    _executive_conclusion,
    _assessment_revision,
    _source_inventory,
    _current_baseline,
    _target_model,
    _maturity_rubric,
    _capability_matrix,
):
    _section_renderer.__module__ = _PUBLIC_MODULE
