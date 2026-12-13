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

from typing import Iterable

from .catalog import (
    MATURITY_RUBRIC,
    NON_ADDITIVE_MATURITY_STATEMENT,
    TARGET_LEVEL_DEFINITIONS,
    UNIVERSE_OS_DEFINITION,
)
from .markdown_formatting import (
    ARTIFACT_NAME,
    NON_ADDITIVE_DISCLAIMER,
    _cell,
    _citations_for,
    _cite,
    _dependency_ordered_gates,
    _gap_priority_key,
    _inline,
    _location_label,
    _mermaid_label,
    _reference_tokens,
)
from .markdown_report import markdown_report, render_markdown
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
