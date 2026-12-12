"""Configuration, callbacks, and immutable results for the assessment pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .adapters import AdapterBundle
from .claim_guard import GuardedEvidence
from .evidence import EvidenceBundle
from .evaluators.memory_concurrency_safety import evaluate_memory_concurrency_safety
from .execution import ExecutionEvidence, ExecutionPolicy
from .json_renderer import render_assessment_json, render_schema
from .language_evaluator import evaluate_language_type_system
from .manifest import ManifestBuilder, build_artifact_manifest
from .markdown_renderer import render_markdown
from .model_builder import PublishResult, Renderer
from .models import (
    AssessmentModel,
    AssessmentRevision,
    CapabilityDomain,
    EvidenceConflict,
    GapEntry,
    SourceInventoryEntry,
    ValidationFinding,
)
from .public_api_compat import bind_public_function, bind_public_type
from .publication_ownership import (
    validate_repository_output_boundary as _validate_repository_output_boundary,
)
from .table_renderer import (
    render_capability_matrix_csv,
    render_capability_matrix_json,
    render_gap_register_csv,
    render_gap_register_json,
)


NETWORK_ENABLED = EXTERNAL_COMMANDS_ENABLED = False


def read_only_execution_policy() -> ExecutionPolicy:
    """Return the explicit, disabled-by-default local execution policy."""

    return ExecutionPolicy()

EXIT_OK = 0
EXIT_REPOSITORY_DRIFT = 3
EXIT_PIPELINE_ERROR = 4
EXIT_VALIDATION_FAILED = 5
EXIT_RENDER_PARITY_FAILED = 6

STAGE_REVISION = "revision-binder"
STAGE_INVENTORY = "source-inventory"
STAGE_ADAPTER = "evidence-adapter"
STAGE_EVIDENCE = "evidence-collector"
STAGE_CONFLICTS = "conflict-detection"
STAGE_CLAIM_GUARD = "claim-guard"
STAGE_EVALUATORS = "evaluators"
STAGE_ASSEMBLY = "model-assembly"
STAGE_PUBLISH = "validate-and-publish"

PIPELINE_STAGE_ORDER: tuple[str, ...] = (
    STAGE_REVISION,
    STAGE_INVENTORY,
    STAGE_ADAPTER,
    STAGE_EVIDENCE,
    STAGE_CONFLICTS,
    STAGE_CLAIM_GUARD,
    STAGE_EVALUATORS,
    STAGE_ASSEMBLY,
    STAGE_PUBLISH,
)

DEFAULT_RENDERERS: tuple[Renderer, ...] = (
    render_assessment_json,
    render_schema,
    render_capability_matrix_csv,
    render_capability_matrix_json,
    render_gap_register_csv,
    render_gap_register_json,
    render_markdown,
)


@dataclass(frozen=True, slots=True)
class EvaluatorOutput:
    """Normalized domains and gaps produced by one evaluator."""

    name: str
    domains: tuple[CapabilityDomain, ...] = ()
    gaps: tuple[GapEntry, ...] = ()


EvaluatorCallable = Callable[[EvidenceBundle, GuardedEvidence], EvaluatorOutput]


def _run_language_evaluator(
    bundle: EvidenceBundle, guarded: GuardedEvidence
) -> EvaluatorOutput:
    draft = evaluate_language_type_system(bundle, guarded)
    return EvaluatorOutput(
        name="language-type-system",
        domains=(draft.domain,),
        gaps=tuple(draft.gaps),
    )


def _run_memory_evaluator(
    bundle: EvidenceBundle, guarded: GuardedEvidence
) -> EvaluatorOutput:
    evaluation = evaluate_memory_concurrency_safety(bundle, guarded)
    return EvaluatorOutput(
        name="memory-concurrency-safety",
        domains=tuple(draft.domain for draft in evaluation.domain_drafts),
        gaps=tuple(evaluation.gaps),
    )


DEFAULT_EVALUATORS: tuple[EvaluatorCallable, ...] = (
    _run_language_evaluator,
    _run_memory_evaluator,
)


@dataclass(frozen=True, slots=True)
class PipelineConfig:
    """Immutable configuration for one pipeline run."""

    repo_root: Path
    output_dir: Path
    dry_run: bool = False
    execution_policy: ExecutionPolicy = field(default_factory=read_only_execution_policy)
    renderers: tuple[Renderer, ...] = DEFAULT_RENDERERS
    evaluators: tuple[EvaluatorCallable, ...] = DEFAULT_EVALUATORS
    manifest_builder: ManifestBuilder | None = build_artifact_manifest

    def __post_init__(self) -> None:
        object.__setattr__(self, "repo_root", Path(self.repo_root))
        object.__setattr__(self, "output_dir", Path(self.output_dir))
        _validate_repository_output_boundary(self.repo_root, self.output_dir)
        if not isinstance(self.execution_policy, ExecutionPolicy):
            raise TypeError("execution_policy must be an ExecutionPolicy")
        if self.execution_policy.enabled:
            raise ValueError("canonical pipeline execution is not supported")
        object.__setattr__(self, "renderers", tuple(self.renderers))
        object.__setattr__(self, "evaluators", tuple(self.evaluators))


@dataclass(frozen=True, slots=True)
class PipelineContext:
    """Deterministic stage outputs passed to the model assembler."""

    config: PipelineConfig
    revision: AssessmentRevision
    inventory: tuple[SourceInventoryEntry, ...]
    adapter_bundle: AdapterBundle
    evidence_bundle: EvidenceBundle
    conflicts: tuple[EvidenceConflict, ...]
    guarded: GuardedEvidence
    evaluator_outputs: tuple[EvaluatorOutput, ...]
    execution_evidence: tuple[ExecutionEvidence, ...] = ()


ModelAssembler = Callable[[PipelineContext], AssessmentModel]


@dataclass(frozen=True, slots=True)
class StageOutcome:
    """Recorded result of one pipeline stage."""

    name: str
    status: str
    detail: str = ""
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class PipelineResult:
    """Fail-closed outcome of a full pipeline run."""

    exit_code: int
    published: bool
    dry_run: bool
    stages: tuple[StageOutcome, ...]
    revision: AssessmentRevision | None = None
    model: AssessmentModel | None = None
    publish_result: PublishResult | None = None
    findings: tuple[ValidationFinding, ...] = ()
    error_code: str | None = None
    detail: str = ""
    written_paths: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.exit_code == EXIT_OK


_PUBLIC_MODULE = f"{__package__}.pipeline"
for _public_type in (
    EvaluatorOutput,
    PipelineConfig,
    PipelineContext,
    StageOutcome,
    PipelineResult,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)
bind_public_function(read_only_execution_policy, _PUBLIC_MODULE)


__all__ = [
    "DEFAULT_EVALUATORS",
    "DEFAULT_RENDERERS",
    "EXIT_OK",
    "EXIT_PIPELINE_ERROR",
    "EXIT_RENDER_PARITY_FAILED",
    "EXIT_REPOSITORY_DRIFT",
    "EXIT_VALIDATION_FAILED",
    "EXTERNAL_COMMANDS_ENABLED",
    "EvaluatorCallable",
    "EvaluatorOutput",
    "ModelAssembler",
    "NETWORK_ENABLED",
    "PIPELINE_STAGE_ORDER",
    "PipelineConfig",
    "PipelineContext",
    "PipelineResult",
    "STAGE_ADAPTER",
    "STAGE_ASSEMBLY",
    "STAGE_CLAIM_GUARD",
    "STAGE_CONFLICTS",
    "STAGE_EVALUATORS",
    "STAGE_EVIDENCE",
    "STAGE_INVENTORY",
    "STAGE_PUBLISH",
    "STAGE_REVISION",
    "StageOutcome",
    "read_only_execution_policy",
]
