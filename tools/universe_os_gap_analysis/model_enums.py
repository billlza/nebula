"""Closed enum definitions shared by the gap-analysis model layers."""

from __future__ import annotations

from enum import Enum, IntEnum


class ClosedStrEnum(str, Enum):
    """String enum whose serialized representation is its declared value."""


class EvidenceStatus(ClosedStrEnum):
    COMPILER_TOOLING_GA = "Compiler_Tooling_GA"
    BACKEND_SDK_GA = "Backend_SDK_GA"
    INSTALLED_PREVIEW = "Installed_Preview"
    REPO_PREVIEW = "Repo_Preview"
    EXPERIMENTAL = "Experimental"
    PLANNED = "Planned"
    UNSUPPORTED = "Unsupported"
    UNKNOWN = "Unknown"


class TargetLevel(ClosedStrEnum):
    T0_HOSTED_ADJACENCY = "T0_Hosted_Adjacency"
    T1_INDEPENDENT_LANGUAGE_PLATFORM = "T1_Independent_Language_Platform"
    T2_FREESTANDING_SUBSTRATE = "T2_Freestanding_Substrate"
    T3_BOOT_AND_KERNEL_FOUNDATION = "T3_Boot_And_Kernel_Foundation"
    T4_ISOLATED_USERSPACE_PLATFORM = "T4_Isolated_Userspace_Platform"
    T5_OPERABLE_UNIVERSE_OS = "T5_Operable_Universe_OS"


class MaturityScore(IntEnum):
    ABSENT = 0
    NARROW_EXPERIMENT = 1
    REPEATABLE_REPOSITORY_IMPLEMENTATION = 2
    CROSS_HOST_CANDIDATE_CONTRACT = 3
    SUPPORTED_PRODUCTION_CAPABILITY = 4
    MATURE_INDEPENDENT_ECOSYSTEM = 5


class ConfidenceRating(ClosedStrEnum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class GapCategory(ClosedStrEnum):
    LANGUAGE = "Language_Gap"
    IMPLEMENTATION = "Implementation_Gap"
    VERIFICATION = "Verification_Gap"
    ECOSYSTEM = "Ecosystem_Gap"


class ExecutionState(ClosedStrEnum):
    VALIDATED = "Validated"
    NOT_RUN = "NotRun"
    UNAVAILABLE = "Unavailable"
    FAILED = "Failed"


class VerificationState(ClosedStrEnum):
    VALIDATED = "Validated"
    NOT_RUN = "NotRun"
    UNAVAILABLE = "Unavailable"
    FAILED = "Failed"


class LocationKind(ClosedStrEnum):
    LINE_RANGE = "LineRange"
    HEADING = "Heading"
    SYMBOL = "Symbol"
    CASE_ID = "CaseId"
    MANIFEST_KEY = "ManifestKey"
    WORKFLOW_JOB = "WorkflowJob"


class RevisionOrigin(ClosedStrEnum):
    TAGGED_RELEASE = "TaggedRelease"
    COMMITTED_REVISION = "CommittedRevision"
    CURRENT_WORKTREE = "CurrentWorktree"
    EXECUTION_ARTIFACT = "ExecutionArtifact"


class EvidenceKind(ClosedStrEnum):
    SOURCE = "Source"
    TEST_DEFINITION = "TestDefinition"
    TEST_EXECUTION = "TestExecution"
    SPECIFICATION = "Specification"
    RFC = "RFC"
    RELEASE = "Release"
    WORKFLOW = "Workflow"
    ARTIFACT = "Artifact"
    EXAMPLE = "Example"
    NON_CLAIM = "NonClaim"


class Ownership(ClosedStrEnum):
    NEBULA_OWNED = "NebulaOwned"
    HOST_OWNED = "HostOwned"
    OPERATIONS_OWNED = "OperationsOwned"


class Severity(ClosedStrEnum):
    CRITICAL = "Critical"
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class FindingSeverity(ClosedStrEnum):
    ERROR = "Error"
    WARNING = "Warning"
    INFO = "Info"


class SourceCategory(ClosedStrEnum):
    SOURCE_CODE = "SourceCode"
    README = "README"
    ROADMAP = "Roadmap"
    CHANGELOG = "Changelog"
    RELEASE_NOTES = "ReleaseNotes"
    SPECIFICATION = "Specification"
    RFC = "RFC"
    TEST = "Test"
    BUILD_CONFIGURATION = "BuildConfiguration"
    CI_WORKFLOW = "CIWorkflow"
    RELEASE_WORKFLOW = "ReleaseWorkflow"
    RUNTIME = "Runtime"
    STANDARD_LIBRARY = "StandardLibrary"
    OFFICIAL_PACKAGE = "OfficialPackage"
    EXAMPLE = "Example"
    UNIVERSE_OS_DOCUMENT = "UniverseOSDocument"
    GATE_REGISTRY = "GateRegistry"
    ARTIFACT = "Artifact"


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.models"

for _public_type in (
    ClosedStrEnum,
    EvidenceStatus,
    TargetLevel,
    MaturityScore,
    ConfidenceRating,
    GapCategory,
    ExecutionState,
    VerificationState,
    LocationKind,
    RevisionOrigin,
    EvidenceKind,
    Ownership,
    Severity,
    FindingSeverity,
    SourceCategory,
):
    _public_type.__module__ = _PUBLIC_MODULE
