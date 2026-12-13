"""Deterministic, read-only orchestration for the assessment pipeline (Task 12.1).

This module is the single place that *connects* the independently built stages
into one deterministic, read-only, fail-closed pipeline:

    Revision Binder -> Source Inventory -> Evidence Collector/Normalizer ->
    Claim Guard -> Evaluators -> (Maturity / gap register / roadmap) ->
    canonical model builder -> Validator -> Renderers (via ``publish_assessment``)

The command-line boundary (:mod:`tools.universe_os_gap_analysis.cli`) stays thin
and delegates here so the orchestration logic has one home and can be unit
tested without spawning a process.

Execution policy (explicit and read-only by default):

* No network access (``NETWORK_ENABLED`` is ``False``).
* No external command execution (``EXTERNAL_COMMANDS_ENABLED`` is ``False``).
  The canonical pipeline rejects enabled execution policies until execution
  artifacts have an atomic publication and structured-provenance boundary;
  allowlisted execution remains available only through the standalone runner.
* The repository is only ever read; the sole write target is the explicit
  ``--output-dir``, and even then only when the run is *not* a dry run and the
  whole publish transaction succeeds.

Fail-closed exit-code contract (Requirements 1.1-1.6, 9.6, 9.7, 14.1-14.7):

* :data:`EXIT_OK` (0) -- the model validated, every artifact rendered and passed
  cross-artifact parity, and (unless this was a dry run) the artifacts were
  published atomically.
* :data:`EXIT_REPOSITORY_DRIFT` (3) -- the bound revision / worktree fingerprint
  drifted (or the revision could not be bound coherently). Nothing is published.
* :data:`EXIT_PIPELINE_ERROR` (4) -- an upstream analytic stage failed (inventory
  discovery, evidence collection, an evaluator, or model assembly). Nothing is
  published.
* :data:`EXIT_VALIDATION_FAILED` (5) -- the canonical model failed validation.
  Nothing is published (all-or-nothing; Requirement 9.7).
* :data:`EXIT_RENDER_PARITY_FAILED` (6) -- the model validated but a renderer
  failed or an artifact broke cross-artifact reference parity. Nothing is
  published.

Any non-zero exit means *no* artifact was written, so a partially valid report
can never be left behind. A dry run exercises every stage (including validation,
rendering, and parity) but writes nothing, returning ``EXIT_OK`` only when the
full transaction would have succeeded.

The concrete assembly of evaluator drafts into the fully curated canonical model
is the repository-baseline task (Task 14.2); this module keeps that step
*pluggable* through the ``assembler`` argument so the orchestration and the
fail-closed contract can be exercised independently of the curated baseline. The
default assembler wires the deterministic stages that compose today and hands the
result to :func:`~tools.universe_os_gap_analysis.model_builder.build_assessment_model`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from .adapters import AdapterBundle, adapt_repository_evidence
from .claim_guard import GuardedEvidence, guard_evidence
from .evaluators.memory_concurrency_safety import evaluate_memory_concurrency_safety
from .evidence import EvidenceBundle, collect_evidence, detect_evidence_conflicts
from .execution import ExecutionEvidence, ExecutionPolicy
from .inventory import InventoryError, discover_source_inventory
from .json_renderer import render_assessment_json, render_schema
from .language_evaluator import evaluate_language_type_system
from .manifest import ManifestBuilder, build_artifact_manifest
from .markdown_renderer import render_markdown
from .model_builder import (
    PublishResult,
    Renderer,
    build_assessment_model,
    publish_assessment,
)
from .models import (
    AssessmentModel,
    AssessmentRevision,
    CapabilityDomain,
    EvidenceConflict,
    GapEntry,
    SourceInventoryEntry,
    ValidationFinding,
)
from .pipeline_contract import (
    DEFAULT_EVALUATORS,
    DEFAULT_RENDERERS,
    EXIT_OK,
    EXIT_PIPELINE_ERROR,
    EXIT_RENDER_PARITY_FAILED,
    EXIT_REPOSITORY_DRIFT,
    EXIT_VALIDATION_FAILED,
    EXTERNAL_COMMANDS_ENABLED,
    NETWORK_ENABLED,
    PIPELINE_STAGE_ORDER,
    STAGE_ADAPTER,
    STAGE_ASSEMBLY,
    STAGE_CLAIM_GUARD,
    STAGE_CONFLICTS,
    STAGE_EVALUATORS,
    STAGE_EVIDENCE,
    STAGE_INVENTORY,
    STAGE_PUBLISH,
    STAGE_REVISION,
    EvaluatorCallable,
    EvaluatorOutput,
    ModelAssembler,
    PipelineConfig,
    PipelineContext,
    PipelineResult,
    StageOutcome,
    read_only_execution_policy,
)
from .pipeline_revision import require_same_source_identity
from .publication_workspace import publication_workspace
from .revision import RevisionBinder, RevisionBindingError
from .table_renderer import (
    render_capability_matrix_csv,
    render_capability_matrix_json,
    render_gap_register_csv,
    render_gap_register_json,
)

# Preserve the historical wildcard imports of this module.
__all__ = [
    "DEFAULT_EVALUATORS", "DEFAULT_RENDERERS", "EXIT_OK", "EXIT_PIPELINE_ERROR",
    "EXIT_RENDER_PARITY_FAILED", "EXIT_REPOSITORY_DRIFT", "EXIT_VALIDATION_FAILED",
    "EXTERNAL_COMMANDS_ENABLED", "NETWORK_ENABLED", "PIPELINE_STAGE_ORDER",
    "STAGE_ADAPTER", "STAGE_ASSEMBLY", "STAGE_CLAIM_GUARD", "STAGE_CONFLICTS",
    "STAGE_EVALUATORS", "STAGE_EVIDENCE", "STAGE_INVENTORY", "STAGE_PUBLISH",
    "STAGE_REVISION", "AdapterBundle", "AssessmentModel", "AssessmentRevision",
    "Callable", "CapabilityDomain", "EvaluatorCallable", "EvaluatorOutput",
    "EvidenceBundle", "EvidenceConflict", "ExecutionEvidence", "ExecutionPolicy",
    "GapEntry", "GuardedEvidence", "InventoryError", "ManifestBuilder",
    "ModelAssembler", "Path", "PipelineConfig", "PipelineContext", "PipelineResult",
    "PublishResult", "Renderer", "RevisionBinder", "RevisionBindingError", "Sequence",
    "SourceInventoryEntry", "StageOutcome", "ValidationFinding",
    "adapt_repository_evidence", "annotations", "build_artifact_manifest",
    "build_assessment_model", "collect_evidence", "dataclass",
    "default_model_assembler", "detect_evidence_conflicts", "discover_source_inventory",
    "evaluate_language_type_system", "evaluate_memory_concurrency_safety", "field",
    "guard_evidence", "publication_workspace", "publish_assessment",
    "read_only_execution_policy", "render_assessment_json",
    "render_capability_matrix_csv", "render_capability_matrix_json",
    "render_gap_register_csv", "render_gap_register_json", "render_markdown",
    "render_schema", "require_same_source_identity", "run_pipeline",
]


def default_model_assembler(context: PipelineContext) -> AssessmentModel:
    """Assemble the canonical model from the deterministic pipeline context.

    This wires the evaluator domains/gaps and the collected revision, inventory,
    evidence, and conflicts into the single
    :class:`~tools.universe_os_gap_analysis.models.AssessmentModel` via
    :func:`build_assessment_model`. It never fabricates maturity, gates, or
    assessments: the curated baseline (Task 14.2) supplies those through a custom
    assembler. When the assembled model is incomplete for a publishable report,
    the validator flags it and the pipeline fails closed rather than emitting a
    partially valid report.
    """

    domains: list[CapabilityDomain] = []
    seen_domains: set[str] = set()
    gaps: dict[str, GapEntry] = {}
    for output in context.evaluator_outputs:
        for domain in output.domains:
            key = str(domain.id)
            if key not in seen_domains:
                seen_domains.add(key)
                domains.append(domain)
        for gap in output.gaps:
            gaps[str(gap.id)] = gap

    return build_assessment_model(
        revision=context.revision,
        source_inventory=context.inventory,
        evidence_records=context.evidence_bundle.records,
        conflicts=context.conflicts,
        domains=tuple(domains),
        gaps=tuple(gaps.values()),
    )


def run_pipeline(
    config: PipelineConfig,
    *,
    assembler: ModelAssembler | None = None,
) -> PipelineResult:
    """Run the full deterministic, read-only, fail-closed assessment pipeline.

    Stages run in the fixed order documented in :data:`PIPELINE_STAGE_ORDER`. The
    first stage failure aborts the run and returns a non-zero exit code with no
    artifacts published. See the module docstring for the exit-code contract.
    """

    if not isinstance(config, PipelineConfig):
        raise TypeError("config must be a PipelineConfig")
    # The curated repository baseline (Task 14.2) is the default assembler: it
    # runs every domain evaluator and produces a complete, publishable model for
    # the real repository. Callers may still inject a custom assembler (e.g. the
    # fail-closed pipeline tests) to exercise the exit-code contract in isolation.
    if assembler is not None:
        assemble = assembler
    else:
        from .baseline import build_curated_model

        assemble = build_curated_model

    repo_root = config.repo_root
    output_dir = config.output_dir
    revision_exclusions = (output_dir, publication_workspace(output_dir))
    stages: list[StageOutcome] = []

    # -- Stage: Revision Binder (fail closed on drift / binding failure). ---- #
    try:
        revision = RevisionBinder().bind(repo_root, revision_exclusions)
    except RevisionBindingError as error:
        drift = error.code in {"REV-DRIFT", "REV-ROOT-DRIFT"}
        exit_code = EXIT_REPOSITORY_DRIFT if drift else EXIT_PIPELINE_ERROR
        stages.append(
            StageOutcome(STAGE_REVISION, "failed", error.message, error.code)
        )
        return PipelineResult(
            exit_code=exit_code,
            published=False,
            dry_run=config.dry_run,
            stages=tuple(stages),
            error_code=error.code,
            detail=f"{error.code}: {error.message}",
        )
    stages.append(
        StageOutcome(STAGE_REVISION, "ok", f"commit {revision.commit_id[:12]}")
    )

    # -- Stage: Source Inventory. -------------------------------------------- #
    try:
        inventory = tuple(discover_source_inventory(repo_root, revision))
    except InventoryError as error:
        return _stage_failure(
            stages, STAGE_INVENTORY, error.code, str(error), revision, config
        )
    except (OSError, ValueError, TypeError) as error:
        return _stage_failure(
            stages, STAGE_INVENTORY, "INV-UNEXPECTED", str(error), revision, config
        )
    stages.append(
        StageOutcome(STAGE_INVENTORY, "ok", f"{len(inventory)} entries")
    )

    # -- Stage: repository evidence adapter (feeds the collector). ----------- #
    try:
        adapter_bundle = adapt_repository_evidence(repo_root, inventory)
    except InventoryError as error:
        return _stage_failure(
            stages, STAGE_ADAPTER, error.code, str(error), revision, config
        )
    except (OSError, ValueError, TypeError) as error:
        return _stage_failure(
            stages, STAGE_ADAPTER, "INV-ADAPTER", str(error), revision, config
        )
    stages.append(StageOutcome(STAGE_ADAPTER, "ok"))

    # -- Stage: Evidence Collector / Normalizer. ----------------------------- #
    # The default policy runs no commands, so there is no execution evidence.
    execution_evidence: tuple[ExecutionEvidence, ...] = ()
    try:
        evidence_bundle = collect_evidence(
            revision, inventory, adapter_bundle, execution_evidence
        )
    except (ValueError, TypeError) as error:
        return _stage_failure(
            stages, STAGE_EVIDENCE, "EVD-COLLECT", str(error), revision, config
        )
    stages.append(
        StageOutcome(STAGE_EVIDENCE, "ok", f"{len(evidence_bundle.records)} records")
    )

    # -- Stage: evidence conflict detection. --------------------------------- #
    try:
        conflicts = detect_evidence_conflicts(evidence_bundle)
    except (ValueError, TypeError) as error:
        return _stage_failure(
            stages, STAGE_CONFLICTS, "CNF-DETECT", str(error), revision, config
        )
    stages.append(
        StageOutcome(STAGE_CONFLICTS, "ok", f"{len(conflicts)} conflicts")
    )

    # -- Stage: Claim Guard. ------------------------------------------------- #
    try:
        guarded = guard_evidence(evidence_bundle)
    except (ValueError, TypeError) as error:
        return _stage_failure(
            stages, STAGE_CLAIM_GUARD, "CLM-GUARD", str(error), revision, config
        )
    stages.append(StageOutcome(STAGE_CLAIM_GUARD, "ok"))

    # -- Stage: Evaluators. -------------------------------------------------- #
    try:
        evaluator_outputs = tuple(
            evaluator(evidence_bundle, guarded) for evaluator in config.evaluators
        )
    except (ValueError, TypeError) as error:
        return _stage_failure(
            stages, STAGE_EVALUATORS, "EVAL-RUN", str(error), revision, config
        )
    stages.append(
        StageOutcome(STAGE_EVALUATORS, "ok", f"{len(evaluator_outputs)} evaluators")
    )

    context = PipelineContext(
        config=config,
        revision=revision,
        inventory=inventory,
        adapter_bundle=adapter_bundle,
        evidence_bundle=evidence_bundle,
        conflicts=conflicts,
        guarded=guarded,
        evaluator_outputs=evaluator_outputs,
        execution_evidence=execution_evidence,
    )

    # -- Stage: canonical model assembly (Maturity/gap/roadmap -> model). ---- #
    try:
        model = assemble(context)
    except Exception as error:  # noqa: BLE001 - any assembly failure fails closed.
        return _stage_failure(
            stages, STAGE_ASSEMBLY, "RPT-ASSEMBLY", str(error), revision, config
        )
    if not isinstance(model, AssessmentModel):
        return _stage_failure(
            stages,
            STAGE_ASSEMBLY,
            "RPT-ASSEMBLY",
            "assembler did not return an AssessmentModel",
            revision,
            config,
        )
    stages.append(StageOutcome(STAGE_ASSEMBLY, "ok"))

    # -- Stage: Validator + Renderers via the all-or-nothing publish gate. --- #
    def verify_final_revision() -> None:
        rebound = RevisionBinder().bind(repo_root, revision_exclusions)
        require_same_source_identity(revision, rebound)

    try:
        publish = publish_assessment(
            model,
            config.renderers,
            output_dir=None if config.dry_run else output_dir,
            manifest_builder=config.manifest_builder,
            pre_commit_check=verify_final_revision,
        )
    except RevisionBindingError as error:
        return _revision_drift_failure(stages, error, revision, model, config)
    if not publish.published:
        if not publish.validation.valid:
            exit_code = EXIT_VALIDATION_FAILED
            code = "RPT-VALIDATION-FAILED"
            detail = "canonical model failed validation; nothing published"
        else:
            exit_code = EXIT_RENDER_PARITY_FAILED
            code = "RPT-RENDER-PARITY-FAILED"
            detail = "rendering or cross-artifact parity failed; nothing published"
        stages.append(StageOutcome(STAGE_PUBLISH, "failed", detail, code))
        return PipelineResult(
            exit_code=exit_code,
            published=False,
            dry_run=config.dry_run,
            stages=tuple(stages),
            revision=revision,
            model=model,
            publish_result=publish,
            findings=publish.findings,
            error_code=code,
            detail=detail,
        )

    detail = "dry run: validated and rendered, nothing written" if config.dry_run else (
        f"published {len(publish.written_paths)} artifacts"
    )
    stages.append(StageOutcome(STAGE_PUBLISH, "ok", detail))
    return PipelineResult(
        exit_code=EXIT_OK,
        published=publish.published and not config.dry_run,
        dry_run=config.dry_run,
        stages=tuple(stages),
        revision=revision,
        model=model,
        publish_result=publish,
        findings=(),
        detail=detail,
        written_paths=publish.written_paths,
    )


def _stage_failure(
    stages: list[StageOutcome],
    name: str,
    code: str,
    detail: str,
    revision: AssessmentRevision | None,
    config: PipelineConfig,
) -> PipelineResult:
    """Record a failed analytic stage and return a fail-closed pipeline result."""

    stages.append(StageOutcome(name, "failed", detail, code))
    return PipelineResult(
        exit_code=EXIT_PIPELINE_ERROR,
        published=False,
        dry_run=config.dry_run,
        stages=tuple(stages),
        revision=revision,
        error_code=code,
        detail=f"{code}: {detail}",
    )


def _revision_drift_failure(
    stages: list[StageOutcome],
    error: RevisionBindingError,
    revision: AssessmentRevision,
    model: AssessmentModel,
    config: PipelineConfig,
) -> PipelineResult:
    """Return the observable fail-closed result for the final revision barrier."""

    stages.append(StageOutcome(STAGE_PUBLISH, "failed", error.message, error.code))
    return PipelineResult(
        exit_code=EXIT_REPOSITORY_DRIFT,
        published=False,
        dry_run=config.dry_run,
        stages=tuple(stages),
        revision=revision,
        model=model,
        error_code=error.code,
        detail=f"{error.code}: {error.message}",
        written_paths=(),
    )
