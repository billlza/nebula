"""Orchestration for deterministic narrative Markdown rendering."""

from __future__ import annotations

from .markdown_formatting import ARTIFACT_NAME, NON_ADDITIVE_DISCLAIMER
from .markdown_sections_core import (
    _assessment_revision,
    _capability_matrix,
    _current_baseline,
    _executive_conclusion,
    _maturity_rubric,
    _source_inventory,
    _target_model,
)
from .markdown_sections_delivery import (
    _evidence_conflicts,
    _gap_register,
    _hard_gate_graph,
    _non_claims,
    _prioritized_roadmap,
    _trust_assumptions,
    _unvalidated_evidence,
)
from .model_builder import RenderedArtifact
from .models import AssessmentModel, EvidenceRecord


def render_markdown(model: AssessmentModel) -> RenderedArtifact:
    """Render the canonical model into the ``assessment.md`` artifact.

    Conforms to the ``Renderer`` callable contract so it can be passed directly
    to :func:`publish_assessment`. ``projected_ids`` is the exact set of
    canonical object identifiers the narrative references, so the publish gate's
    parity check can confirm the renderer introduced no foreign facts.
    """

    if not isinstance(model, AssessmentModel):
        raise TypeError("model must be an AssessmentModel")

    referenced: set[str] = set()
    text = markdown_report(model, referenced=referenced)
    return RenderedArtifact(
        name=ARTIFACT_NAME,
        content=text.encode("utf-8"),
        projected_ids=frozenset(referenced),
    )


def markdown_report(
    model: AssessmentModel, *, referenced: set[str] | None = None
) -> str:
    """Return the deterministic narrative Markdown report as a string.

    ``referenced``, when supplied, is populated with every canonical object
    identifier the report cites, so the caller can build ``projected_ids``.
    """

    if not isinstance(model, AssessmentModel):
        raise TypeError("model must be an AssessmentModel")
    refs = referenced if referenced is not None else set()

    domains_by_id = {str(domain.id): domain for domain in model.domains}
    records_by_id = {str(record.id): record for record in model.evidence_records}

    lines: list[str] = []
    lines.append("# Nebula Universe OS Gap Analysis")
    lines.append("")
    lines.append(f"> {NON_ADDITIVE_DISCLAIMER}")
    lines.append("")
    lines.append(
        "Observed current facts and recommendations are kept in separate, "
        "clearly labelled sections throughout this report."
    )
    lines.append("")

    _executive_conclusion(model, lines, refs, records_by_id)
    _assessment_revision(model, lines, refs)
    _source_inventory(model, lines, refs)
    _current_baseline(model, lines, refs)
    _target_model(model, lines)
    _maturity_rubric(lines)
    _capability_matrix(model, lines, refs, domains_by_id)
    _gap_register(model, lines, refs, domains_by_id)
    _hard_gate_graph(model, lines, refs)
    _prioritized_roadmap(model, lines, refs)
    _evidence_conflicts(model, lines, refs)
    _trust_assumptions(model, lines)
    _non_claims(model, lines)
    _unvalidated_evidence(model, lines, refs)

    # Root identity anchor (Requirement 14.4): the whole report is bound to the
    # repository root object.
    refs.add(str(model.revision.repository_root_id))

    return "\n".join(lines).rstrip("\n") + "\n"


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.markdown_renderer"
render_markdown.__module__ = _PUBLIC_MODULE
markdown_report.__module__ = _PUBLIC_MODULE
