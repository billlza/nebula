"""Deterministic narrative Markdown renderer (Task 11.3).

This module projects the single canonical
:class:`~tools.universe_os_gap_analysis.models.AssessmentModel` into the
human-readable narrative report ``assessment.md``. It is one of the three Task 11
renderers and conforms to the ``Renderer`` contract defined in
:mod:`~tools.universe_os_gap_analysis.model_builder`
(``Renderer = Callable[[AssessmentModel], RenderedArtifact]``), so it can be
handed straight to :func:`~tools.universe_os_gap_analysis.model_builder.publish_assessment`.

The renderer is a *lossless, additive-free projection*: it never introduces a
fact that is not already present in the canonical model. Everything it prints --
every revision field, inventory entry, evidence record, capability score, gap,
Hard-Gate, conflict, assumption, and non-claim -- comes from the model. The only
fixed text it adds is structural narration (section headings, the non-additive
disclaimer, and column labels), never new claims about the repository.

Required sections (Requirement 14.1, and the Task 11.3 acceptance list):

1. Executive conclusion (observed conclusions + recommendations, separated)
2. Assessment revision (three evidence axes kept distinct)
3. Source inventory
4. Current baseline (evidence grouped by ``Evidence_Status``)
5. Target model ``T0``-``T5``
6. Maturity rubric (0-5 ordinal meanings)
7. Capability matrix (one row per domain)
8. Gap register (one row per gap; observed facts separated from recommendations)
9. Mermaid Hard-Gate dependency DAG
10. Prioritized parallel roadmap (observed facts separated from recommendations)
11. Evidence conflicts
12. Trust assumptions
13. Non-claims
14. Unvalidated / unexecuted evidence disclosure

Every material conclusion cites a repository-relative path plus the smallest
stable anchor/case/gate identifier available (Requirement 14.4, 14.5). Observed
current facts are kept in typed sections separate from recommendations
(Requirement 14.7). The report states explicitly that capability maturity is
non-additive, is not progress, and is not a schedule (Requirement 3.7, 13.7).

The renderer is deterministic: the canonical model already sorts every
collection by stable identifier, and this module only ever iterates those sorted
collections (or the fixed ``TargetLevel`` / ``MaturityScore`` / ``EvidenceStatus``
enum orders), so identical models always render byte-for-byte identical output.
"""

from __future__ import annotations

import typing as _typing

from . import markdown_formatting as _formatting
from . import markdown_sections_core as _core
from . import markdown_sections_delivery as _delivery
from .catalog import (
    MATURITY_RUBRIC,
    NON_ADDITIVE_MATURITY_STATEMENT,
    TARGET_LEVEL_DEFINITIONS,
    UNIVERSE_OS_DEFINITION,
)
from .markdown_formatting import ARTIFACT_NAME, NON_ADDITIVE_DISCLAIMER
from .markdown_report import markdown_report, render_markdown
from .model_builder import RenderedArtifact
from .models import (
    AssessmentModel,
    CapabilityAssessment,
    CapabilityDomain,
    EvidenceRecord,
    EvidenceStatus,
    ExecutionState,
    GapEntry,
    HardGate,
    LocationKind,
    SourceLocation,
    TargetLevel,
)

# Keep historical module attributes bound to their original providers.
Iterable = _typing.Iterable
_cell = _formatting._cell
_citations_for = _formatting._citations_for
_cite = _formatting._cite
_dependency_ordered_gates = _formatting._dependency_ordered_gates
_gap_priority_key = _formatting._gap_priority_key
_inline = _formatting._inline
_location_label = _formatting._location_label
_mermaid_label = _formatting._mermaid_label
_reference_tokens = _formatting._reference_tokens
_assessment_revision = _core._assessment_revision
_capability_matrix = _core._capability_matrix
_current_baseline = _core._current_baseline
_executive_conclusion = _core._executive_conclusion
_maturity_rubric = _core._maturity_rubric
_source_inventory = _core._source_inventory
_target_model = _core._target_model
_evidence_conflicts = _delivery._evidence_conflicts
_gap_register = _delivery._gap_register
_hard_gate_graph = _delivery._hard_gate_graph
_non_claims = _delivery._non_claims
_prioritized_roadmap = _delivery._prioritized_roadmap
_trust_assumptions = _delivery._trust_assumptions
_unvalidated_evidence = _delivery._unvalidated_evidence

# Preserve the historical wildcard imports of this module.
__all__ = [
    "ARTIFACT_NAME", "MATURITY_RUBRIC", "NON_ADDITIVE_DISCLAIMER",
    "NON_ADDITIVE_MATURITY_STATEMENT", "TARGET_LEVEL_DEFINITIONS",
    "UNIVERSE_OS_DEFINITION", "AssessmentModel", "CapabilityAssessment",
    "CapabilityDomain", "EvidenceRecord", "EvidenceStatus", "ExecutionState",
    "GapEntry", "HardGate", "Iterable", "LocationKind", "RenderedArtifact",
    "SourceLocation", "TargetLevel", "annotations", "markdown_report",
    "render_markdown",
]
