"""Frozen public-surface manifest captured from the pre-split modules."""

from __future__ import annotations


PACKAGE = "tools.universe_os_gap_analysis"


def module(suffix: str) -> str:
    return f"{PACKAGE}.{suffix}"


SURFACES = (
    (module("baseline"), module("baseline"),
     ("build_curated_model", "curated_assembler")),
    (module("adapters"), module("adapters"),
     ("RepositoryEvidenceAdapter", "adapt_repository_evidence")),
    (module("adapters"), module("adapter_models"),
     ("AdapterBundle", "CaseManifest", "MetadataRecord",
      "WorkflowArtifactDefinition", "WorkflowJobDefinition")),
    (module("adapters"), module("gate_registry_schema"),
     ("GateDefinition", "SourceDocumentMapping")),
    (module("catalog"), module("catalog_types"),
     ("CapabilityBoundary", "TargetLevelDefinition", "MaturityRubricEntry",
      "ChecklistItemDefinition", "CapabilityDefinition", "InitialConclusion",
      "ConclusionEvidence", "EvidencePathNode")),
    (module("catalog"), module("catalog"),
     ("applicable_initial_conclusions", "validate_catalog")),
    (module("evaluator"), module("evaluator_schema"),
     ("EvidenceLayer", "ChecklistItem", "DeclarativeChecklist")),
    (module("evaluator"), module("evaluator"),
     ("ChecklistItemFinding", "DomainDraft", "ChecklistEvaluator")),
    (module("evidence"), module("evidence_core"),
     ("ClaimInput", "EvidenceBundle", "EvidenceConflictDetector",
      "decide_status", "detect_evidence_conflicts")),
    (module("evidence"), module("evidence"),
     ("EvidenceCollector", "collect_evidence")),
    (module("final_validation"), module("final_validation_contract"),
     ("FinalFinding", "FinalValidationResult")),
    (module("final_validation"), module("final_validation"),
     ("validate_final_report",)),
    (module("hard_gate_graph"), module("hard_gate_graph_types"),
     ("HardGateGraphError", "GateDependencyEdge", "GateEdge", "HardGateGraph")),
    (module("hard_gate_graph"), module("hard_gate_graph"),
     ("build_hard_gate_graph",)),
    (module("maturity"), module("maturity_types"),
     ("DomainClass", "DomainMaturityInput", "CapStep", "DomainMaturityResult",
      "MaturityAssessment")),
    (module("maturity"), module("maturity"),
     ("MaturityAssessmentError", "compute_raw_score", "assess_domains")),
    (module("model_builder"), module("assessment_model_builder"),
     ("build_assessment_model", "canonical_reference_ids")),
    (module("model_builder"), module("model_builder"),
     ("RenderedArtifact", "PublishResult", "publish_assessment")),
    (module("pipeline"), module("pipeline_contract"),
     ("EvaluatorOutput", "PipelineConfig", "PipelineContext", "StageOutcome",
      "PipelineResult", "read_only_execution_policy")),
    (module("pipeline"), module("pipeline"),
     ("default_model_assembler", "run_pipeline")),
    (module("revision"), module("revision_types"),
     ("RevisionBindingError", "FingerprintCapture", "FingerprintProvider")),
    (module("revision"), module("revision"), ("RevisionBinder", "bind")),
    (module("roadmap"), module("roadmap_types"),
     ("RoadmapError", "RoadmapLane", "RoadmapWorkstream")),
    (module("roadmap"), module("roadmap_ranking"),
     ("gap_priority_key", "rank_gaps", "GapRanking", "rank_gap_register")),
    (module("roadmap"), module("roadmap_graph"),
     ("ParallelRoadmap", "build_parallel_roadmap")),
    (module("roadmap"), module("roadmap"), ("GapRoadmap", "build_gap_roadmap")),
    (module("target_achievement"), module("target_achievement_types"),
     ("MandatoryDomainRequirement", "ScopedBlocker", "ConflictImpact",
      "UnmetDomain", "TargetLevelAchievement", "TargetAchievementReport")),
    (module("target_achievement"), module("target_achievement"),
     ("TargetAchievementError", "production_backend_blocker",
      "evaluate_target_achievement")),
    (module("evaluators.abi_backend"), module("evaluators.abi_backend_types"),
     ("AbiScope", "AbiBackendCapabilityKind", "AbiBackendChecklistItem")),
    (module("evaluators.abi_backend"), module("evaluators.abi_backend_results"),
     ("AbiBackendDomainDraft", "T1IndependenceAssessment",
      "PrimitiveObjectFinding", "AbiBackendEvaluation")),
    (module("evaluators.abi_backend"), module("evaluators.abi_backend"),
     ("AbiBackendEvaluator", "evaluate_abi_backend")),
    (module("evaluators.application_ecosystem_release"),
     module("evaluators.application_ecosystem_types"),
     ("ResponsibilityGroup", "CapabilityKind", "ApplicationResponsibilityItem",
      "MaturityChecklistItem", "ApplicationResponsibilityDraft",
      "MaturityDomainDraft", "ApplicationEcosystemReleaseEvaluation")),
    (module("evaluators.application_ecosystem_release"),
     module("evaluators.application_ecosystem_release"),
     ("ApplicationEcosystemReleaseEvaluator",
      "evaluate_application_ecosystem_release")),
    (module("evaluators.boot"), module("evaluators.boot_types"),
     ("BootStageKind", "BootGateSpec", "BootStageAssessment")),
    (module("evaluators.boot"), module("evaluators.boot_evaluation"),
     ("BootEvaluation", "BootEvaluator", "evaluate_boot")),
    (module("evaluators.kernel_hardware_driver"),
     module("evaluators.kernel_hardware_driver_types"),
     ("CapabilityAspect", "SubsystemChecklistItem", "SubsystemDomainDraft",
      "KernelHardwareDriverEvaluation")),
    (module("evaluators.kernel_hardware_driver"),
     module("evaluators.kernel_hardware_driver_evaluation"),
     ("KernelHardwareDriverEvaluator", "evaluate_kernel_hardware_driver")),
    (module("evaluators.memory_concurrency_safety"),
     module("evaluators.memory_concurrency_types"),
     ("SafetyModelStrength", "ConcurrencyModelStrength", "CapabilityKind",
      "MemorySafetyChecklistItem", "MemorySafetyDomainDraft",
      "MemorySafetyEvaluation")),
    (module("evaluators.memory_concurrency_safety"),
     module("evaluators.memory_concurrency_evaluation"),
     ("MemoryConcurrencySafetyEvaluator", "evaluate_memory_concurrency_safety")),
    (module("evaluators.observability_security_reliability"),
     module("evaluators._operations_types"),
     ("AssessmentScope", "OperationsGroup", "OperationsScopeStrength",
      "OperationsChecklistItem", "OperationsDomainDraft", "OperationsEvaluation",
      "gate_id")),
    (module("evaluators.observability_security_reliability"),
     module("evaluators.observability_security_reliability"),
     ("ObservabilitySecurityReliabilityEvaluator",
      "evaluate_observability_security_reliability")),
    (module("evaluators.preview_security_obligations"),
     module("evaluators.preview_security_specs"),
     ("SecurityObligation", "SubjectKind", "ObligationSpec")),
    (module("evaluators.preview_security_obligations"),
     module("evaluators.preview_security_obligations"),
     ("PreviewSecuritySubject", "PreviewSecurityObligationEvaluation",
      "PreviewSecurityObligationGenerator", "evaluate_preview_security_obligations")),
    (module("evaluators.runtime_library_package"),
     module("evaluators.runtime_library_package_types"),
     ("LibraryLayer", "RuntimeAspect", "StdAssessmentDimension", "PackageFacet",
      "CapabilityKind", "RuntimeLibraryChecklistItem", "RuntimeLibraryDomainDraft",
      "RuntimeLibraryEvaluation")),
    (module("evaluators.runtime_library_package"),
     module("evaluators.runtime_library_package_evaluation"),
     ("RuntimeLibraryPackageEvaluator", "classify_core_system_import",
      "evaluate_runtime_library_package")),
    (module("evaluators.userspace_services_shell"),
     module("evaluators.userspace_services_shell_types"),
     ("ProcessBoundaryStrength", "UserspaceGateGroup", "CapabilityKind",
      "UserspaceChecklistItem", "UserspaceDomainDraft", "UserspaceEvaluation",
      "gate_id")),
    (module("evaluators.userspace_services_shell"),
     module("evaluators.userspace_services_shell_evaluation"),
     ("UserspaceServicesShellEvaluator", "evaluate_userspace_services_shell")),
)


FUNCTION_SIGNATURES = {
    (module("baseline"), "build_curated_model"):
        "(context: \"'PipelineContext'\") -> 'AssessmentModel'",
    (module("baseline"), "curated_assembler"):
        "(context: \"'PipelineContext'\") -> 'AssessmentModel'",
    (module("adapters"), "adapt_repository_evidence"):
        "(repo_root: 'Path', inventory: 'Iterable[SourceInventoryEntry]') -> 'AdapterBundle'",
    (module("catalog"), "applicable_initial_conclusions"):
        "(evidence: 'Iterable[ConclusionEvidence]') -> 'tuple[InitialConclusion, ...]'",
    (module("catalog"), "validate_catalog"): "() -> 'None'",
    (module("evidence"), "decide_status"):
        "(*, source_path: 'str | None', plan_only: 'bool', negative_claim: 'bool', audited_absence: 'bool', proposed_status: 'EvidenceStatus | None' = None) -> 'EvidenceStatus'",
    (module("evidence"), "collect_evidence"):
        "(revision: 'AssessmentRevision', inventory: 'Iterable[SourceInventoryEntry]', bundle: 'AdapterBundle', execution_evidence: 'Iterable[ExecutionEvidence]' = ()) -> 'EvidenceBundle'",
    (module("evidence"), "detect_evidence_conflicts"):
        "(bundle: 'EvidenceBundle') -> 'tuple[EvidenceConflict, ...]'",
    (module("final_validation"), "validate_final_report"):
        "(artifacts_dir: 'str | Path') -> 'FinalValidationResult'",
    (module("hard_gate_graph"), "build_hard_gate_graph"):
        "(gates: 'Iterable[HardGate]', *, edges: 'Iterable[GateDependencyEdge] | None' = None, gate_scores: 'Mapping[str, int] | None' = None) -> 'HardGateGraph'",
    (module("maturity"), "compute_raw_score"):
        "(inp: 'DomainMaturityInput') -> 'MaturityScore'",
    (module("maturity"), "assess_domains"):
        "(inputs: 'Iterable[DomainMaturityInput]', graph: 'HardGateGraph') -> 'MaturityAssessment'",
    (module("model_builder"), "build_assessment_model"):
        "(*, revision: 'AssessmentRevision', source_inventory: 'Iterable[SourceInventoryEntry]' = (), evidence_records: 'Iterable[EvidenceRecord]' = (), conflicts: 'Iterable[EvidenceConflict]' = (), target_levels: 'Iterable[TargetLevel] | None' = None, domains: 'Iterable[CapabilityDomain]' = (), assessments: 'Iterable[CapabilityAssessment]' = (), gaps: 'Iterable[GapEntry]' = (), hard_gates: 'Iterable[HardGate]' = (), assumptions: 'Iterable[str]' = (), non_claims: 'Iterable[str]' = (), observed_conclusions: 'Iterable[ObservedConclusion]' = (), recommendations: 'Iterable[Recommendation]' = (), validate: 'bool' = True) -> 'AssessmentModel'",
    (module("model_builder"), "canonical_reference_ids"):
        "(model: 'AssessmentModel') -> 'frozenset[str]'",
    (module("pipeline"), "read_only_execution_policy"): "() -> 'ExecutionPolicy'",
    (module("pipeline"), "default_model_assembler"):
        "(context: 'PipelineContext') -> 'AssessmentModel'",
    (module("pipeline"), "run_pipeline"):
        "(config: 'PipelineConfig', *, assembler: 'ModelAssembler | None' = None) -> 'PipelineResult'",
    (module("revision"), "bind"):
        "(repo_root: 'Path', assessment_output_paths: 'Sequence[Path]' = (), clock: 'Callable[[], datetime] | None' = None, *, fingerprint_provider: 'FingerprintProvider | None' = None) -> 'AssessmentRevision'",
    (module("roadmap"), "gap_priority_key"):
        "(gap: 'GapEntry') -> 'tuple[int, int, int, int, str]'",
    (module("roadmap"), "rank_gaps"):
        "(gaps: 'GapRegister | Iterable[GapEntry]') -> 'tuple[GapEntry, ...]'",
    (module("roadmap"), "rank_gap_register"):
        "(register: 'GapRegister') -> 'GapRanking'",
    (module("roadmap"), "build_parallel_roadmap"):
        "(workstreams: 'Iterable[RoadmapWorkstream] | None' = None) -> 'ParallelRoadmap'",
    (module("roadmap"), "build_gap_roadmap"):
        "(register: 'GapRegister', *, roadmap: 'ParallelRoadmap | None' = None) -> 'GapRoadmap'",
    (module("target_achievement"), "production_backend_blocker"):
        "(*, reason: 'str' = 'Production compilation still depends on generated C++ and external host tooling with no accepted independent bootstrap path, so T1_Independent_Language_Platform remains unachieved.', active: 'bool' = True) -> 'ScopedBlocker'",
    (module("target_achievement"), "evaluate_target_achievement"):
        "(*, assessment: 'MaturityAssessment', graph: 'HardGateGraph', mandatory_requirements: 'Iterable[MandatoryDomainRequirement]', scoped_blockers: 'Iterable[ScopedBlocker]' = (), conflict_impacts: 'Iterable[ConflictImpact]' = (), validation_ok: 'bool' = True, gate_threshold: 'MaturityScore' = <MaturityScore.CROSS_HOST_CANDIDATE_CONTRACT: 3>) -> 'TargetAchievementReport'",
}


for evaluator, result in (
    ("abi_backend", "AbiBackendEvaluation"),
    ("application_ecosystem_release", "ApplicationEcosystemReleaseEvaluation"),
    ("boot", "BootEvaluation"),
    ("kernel_hardware_driver", "KernelHardwareDriverEvaluation"),
    ("memory_concurrency_safety", "MemorySafetyEvaluation"),
    ("observability_security_reliability", "OperationsEvaluation"),
    ("runtime_library_package", "RuntimeLibraryEvaluation"),
    ("userspace_services_shell", "UserspaceEvaluation"),
):
    FUNCTION_SIGNATURES[(module(f"evaluators.{evaluator}"), f"evaluate_{evaluator}")] = (
        "(bundle: 'EvidenceBundle', guarded: 'GuardedEvidence | None' = None) -> "
        f"'{result}'"
    )

FUNCTION_SIGNATURES.update(
    {
        (module("evaluators.observability_security_reliability"), "gate_id"):
            "(group: 'OperationsGroup') -> 'StableId'",
        (module("evaluators.preview_security_obligations"),
         "evaluate_preview_security_obligations"):
            "(bundle: 'EvidenceBundle', evaluation: 'ApplicationEcosystemReleaseEvaluation | None' = None, guarded: 'GuardedEvidence | None' = None) -> 'PreviewSecurityObligationEvaluation'",
        (module("evaluators.runtime_library_package"), "classify_core_system_import"):
            "(module_path: 'str', *, resolver_support: 'bool', implementation_support: 'bool') -> 'EvidenceStatus'",
        (module("evaluators.userspace_services_shell"), "gate_id"):
            "(gate_group: 'UserspaceGateGroup') -> 'StableId'",
    }
)


PRIVATE_FACADE_NAMES = {
    module("revision"): ("RepositoryState", "VersionRead"),
    module("final_validation"): (
        "FindingSink", "load_artifacts", "parse_json", "check_schema",
        "check_table_parity",
    ),
}


# Imported names that were directly reachable from the monolithic modules.
# They are intentionally not added to the curated ``__all__`` lists, but direct
# attribute access remains compatible with callers that used the legacy paths.
LEGACY_IMPORTED_BINDINGS = (
    (module("baseline"), module("identifiers"), ("StableId",)),
    (module("baseline"), module("models"),
     ("CapabilityAssessment", "EvidenceKind", "HardGate")),
    (module("baseline"), module("language_evaluator"),
     ("evaluate_language_type_system",)),
    (module("baseline"), module("evaluators.abi_backend"),
     ("evaluate_abi_backend",)),
    (module("baseline"), module("evaluators.application_ecosystem_release"),
     ("evaluate_application_ecosystem_release",)),
    (module("baseline"), module("evaluators.boot"), ("evaluate_boot",)),
    (module("baseline"), module("evaluators.kernel_hardware_driver"),
     ("evaluate_kernel_hardware_driver",)),
    (module("baseline"), module("evaluators.memory_concurrency_safety"),
     ("evaluate_memory_concurrency_safety",)),
    (module("baseline"), module("evaluators.observability_security_reliability"),
     ("evaluate_observability_security_reliability",)),
    (module("baseline"), module("evaluators.preview_security_obligations"),
     ("evaluate_preview_security_obligations",)),
    (module("baseline"), module("evaluators.runtime_library_package"),
     ("evaluate_runtime_library_package",)),
    (module("baseline"), module("evaluators.userspace_services_shell"),
     ("evaluate_userspace_services_shell",)),
    (module("adapters"), "dataclasses", ("dataclass", "field")),
    (module("adapters"), "typing", ("Any", "Mapping")),
    (module("adapters"), module("gate_registry_schema"),
     ("GATE_REGISTRY_VERSION",)),
    (module("adapters"), module("inventory"), ("InventoryError",)),
    (module("adapters"), module("models"), ("ExecutionState",)),
    (module("catalog"), "dataclasses", ("dataclass",)),
    (module("catalog"), "enum", ("Enum",)),
    (module("evaluator"), "dataclasses", ("field",)),
    (module("evaluator"), module("identifiers"),
     ("RepositoryPath", "StableId")),
    (module("evaluator"), module("models"),
     ("ClosedStrEnum", "EvidenceKind")),
    (module("evidence"), "dataclasses", ("dataclass", "field")),
    (module("evidence"), "typing", ("Mapping",)),
    (module("evidence"), module("adapters"),
     ("CaseManifest", "GateDefinition", "MetadataRecord",
      "SourceDocumentMapping", "WorkflowJobDefinition")),
    (module("evidence"), module("identifiers"),
     ("RepositoryPath", "StableId")),
    (module("evidence"), module("models"),
     ("ConfidenceRating", "EvidenceConflict", "EvidenceKind",
      "EvidenceRecord", "EvidenceScope", "EvidenceStatus", "ExecutionState",
      "LocationKind", "RevisionOrigin", "SourceCategory", "SourceLocation",
      "TargetLevel", "VerificationState")),
    (module("final_validation"), "dataclasses", ("dataclass", "field")),
    (module("final_validation"), "typing", ("Iterable", "Mapping", "Sequence")),
    (module("final_validation"), "jsonschema", ("Draft202012Validator",)),
    (module("final_validation"), "jsonschema.exceptions", ("SchemaError",)),
    (module("final_validation"), module("catalog"),
     ("NON_ADDITIVE_MATURITY_STATEMENT",)),
    (module("final_validation"), module("manifest"), ("artifact_digest",)),
    (module("final_validation"), module("table_renderer"),
     ("CAPABILITY_MATRIX_COLUMNS", "CAPABILITY_MATRIX_CSV",
      "GAP_REGISTER_COLUMNS", "GAP_REGISTER_CSV")),
    (module("hard_gate_graph"), "dataclasses", ("dataclass", "field")),
    (module("hard_gate_graph"), module("identifiers"),
     ("ReferenceId", "reference")),
    (module("maturity"), "dataclasses", ("dataclass",)),
    (module("maturity"), "enum", ("Enum",)),
    (module("maturity"), "typing", ("Mapping",)),
    (module("maturity"), module("identifiers"), ("ReferenceId",)),
    (module("maturity"), module("models"),
     ("ConfidenceRating", "EvidenceKind", "EvidenceStatus")),
    (module("model_builder"), "pathlib", ("Path",)),
    (module("model_builder"), module("models"),
     ("AssessmentRevision", "CapabilityAssessment", "CapabilityDomain",
      "EvidenceConflict", "EvidenceRecord", "GapEntry", "HardGate",
      "ObservedConclusion", "Recommendation", "SourceInventoryEntry",
      "TargetLevel")),
    (module("pipeline"), "dataclasses", ("dataclass", "field")),
    (module("pipeline"), "pathlib", ("Path",)),
    (module("pipeline"), "typing", ("Callable", "Sequence")),
    (module("pipeline"), module("adapters"), ("AdapterBundle",)),
    (module("pipeline"), module("claim_guard"), ("GuardedEvidence",)),
    (module("pipeline"), module("evidence"), ("EvidenceBundle",)),
    (module("pipeline"), module("evaluators.memory_concurrency_safety"),
     ("evaluate_memory_concurrency_safety",)),
    (module("pipeline"), module("execution"), ("ExecutionPolicy",)),
    (module("pipeline"), module("json_renderer"),
     ("render_assessment_json", "render_schema")),
    (module("pipeline"), module("language_evaluator"),
     ("evaluate_language_type_system",)),
    (module("pipeline"), module("manifest"),
     ("ManifestBuilder", "build_artifact_manifest")),
    (module("pipeline"), module("markdown_renderer"), ("render_markdown",)),
    (module("pipeline"), module("model_builder"), ("PublishResult", "Renderer")),
    (module("pipeline"), module("models"),
     ("EvidenceConflict", "SourceInventoryEntry", "ValidationFinding")),
    (module("pipeline"), module("table_renderer"),
     ("render_capability_matrix_csv", "render_capability_matrix_json",
      "render_gap_register_csv", "render_gap_register_json")),
    (module("revision"), "dataclasses", ("dataclass",)),
    (module("revision"), "typing", ("Protocol",)),
    (module("revision"), module("models"), ("ExcludedPath",)),
    (module("roadmap"), "dataclasses", ("field",)),
    (module("roadmap"), "enum", ("Enum",)),
    (module("roadmap"), "typing", ("Iterable", "Mapping")),
    (module("roadmap"), module("identifiers"), ("reference",)),
    (module("target_achievement"), "dataclasses", ("dataclass", "field")),
    (module("target_achievement"), module("identifiers"),
     ("ReferenceId", "reference")),
    (module("evaluators.application_ecosystem_release"), module("models"),
     ("EvidenceKind",)),
    (module("evaluators.boot"), module("models"), ("EvidenceKind",)),
    (module("evaluators.kernel_hardware_driver"), module("models"),
     ("EvidenceKind",)),
    (module("evaluators.observability_security_reliability"), module("models"),
     ("EvidenceKind",)),
    (module("evaluators.preview_security_obligations"), module("models"),
     ("ClosedStrEnum",)),
    (module("evaluators.runtime_library_package"), module("models"),
     ("EvidenceKind",)),
    (module("evaluators.userspace_services_shell"), module("models"),
     ("EvidenceKind",)),
)


LEGACY_MODULE_BINDINGS = {
    module("adapters"): ("hashlib", "json", "os", "re", "stat", "tomllib"),
    module("final_validation"): ("csv", "io", "json", "re"),
    module("model_builder"): ("dataclasses", "shutil", "tempfile"),
}


LEGACY_PUBLIC_NAMES = {
    module("baseline"): frozenset("""
        AssessmentModel AssumptionCategory CapabilityAssessment CapabilityDomain
        ConfidenceRating EvidenceBundle EvidenceKind EvidenceRecord EvidenceStatus
        GapEntry GuardedEvidence HardGate INITIAL_CONCLUSIONS Iterable LocationKind
        MaturityScore NON_ADDITIVE_MATURITY_STATEMENT ObservedConclusion Recommendation
        SourceInventoryEntry StableId TYPE_CHECKING TargetLevel TrustAssumptionAuditor
        annotations build_assessment_model build_curated_model curated_assembler dataclasses
        evaluate_abi_backend evaluate_application_ecosystem_release evaluate_boot
        evaluate_kernel_hardware_driver evaluate_language_type_system
        evaluate_memory_concurrency_safety evaluate_observability_security_reliability
        evaluate_preview_security_obligations evaluate_runtime_library_package
        evaluate_userspace_services_shell reference stable_id
    """.split()),
    module("model_builder"): frozenset("""
        AssessmentModel AssessmentRevision Callable CapabilityAssessment CapabilityDomain
        EvidenceConflict EvidenceRecord FindingSeverity GapEntry HardGate Iterable
        ObservedConclusion Path PublishResult RPT_DUPLICATE_ARTIFACT RPT_MANIFEST_FAILED
        RPT_PARITY_FOREIGN_FACT RPT_PARITY_MISSING_PROJECTION RPT_PUBLISH_INVALID_MODEL
        RPT_RENDER_FAILED Recommendation RenderedArtifact Renderer Sequence
        SourceInventoryEntry TYPE_CHECKING TargetLevel ValidationFinding ValidationResult
        annotations build_assessment_model canonical_reference_ids dataclass dataclasses
        os publish_assessment re shutil tempfile validate_assessment_model
    """.split()),
}


__all__ = [
    "FUNCTION_SIGNATURES",
    "LEGACY_IMPORTED_BINDINGS",
    "LEGACY_MODULE_BINDINGS",
    "LEGACY_PUBLIC_NAMES",
    "PACKAGE",
    "PRIVATE_FACADE_NAMES",
    "SURFACES",
]
