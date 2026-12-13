"""Declarative observability capability specifications."""

from __future__ import annotations

from ..identifiers import StableId
from ..models import GapCategory, TargetLevel
from ._operations_types import (
    AssessmentScope,
    OperationsChecklistItem,
    OperationsGroup,
)

OBSERVABILITY_CHECKLIST: tuple[OperationsChecklistItem, ...] = (
    # Compiler / hosted-service scope (Requirement 9.1).
    OperationsChecklistItem(
        capability_id=StableId("capability-observability-compiler-diagnostics"),
        name="Compiler diagnostics, LSP, formatter, and explain data",
        group=OperationsGroup.OBSERVABILITY,
        scope=AssessmentScope.COMPILER_HOSTED,
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        markers=(
            "source diagnostics",
            "compiler diagnostics",
            "diagnostic",
            "lsp",
            "language server",
            "formatter",
            "explain data",
            "explain output",
        ),
        authoritative_paths=("spec/compiler_pipeline.md", "tests/README.md"),
        unsatisfied_category=GapCategory.VERIFICATION,
        requirement_refs=("9.1", "9.2"),
        acceptance_evidence=(
            ("Compiler diagnostics, LSP, formatter, and explain-data tooling with "
             "direct current implementation evidence; scoped to hosted developer "
             "tooling, not OS observability."),
        ),
        non_claims=(
            ("Compiler diagnostics and hosted developer tooling are not boot, "
             "kernel, driver, or userspace observability."),
        ),
        owner_area="Developer Tooling",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-observability-debug-symbols"),
        name="Debugger integration, stack traces, symbols, and crash dumps",
        group=OperationsGroup.OBSERVABILITY,
        scope=AssessmentScope.COMPILER_HOSTED,
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        markers=(
            "debugger",
            "debug integration",
            "stack trace",
            "backtrace",
            "symbol",
            "symbolication",
            "crash dump",
            "core dump",
            "debug info",
        ),
        authoritative_paths=("spec/compiler_pipeline.md",),
        unsatisfied_category=GapCategory.VERIFICATION,
        requirement_refs=("9.1", "9.2"),
        acceptance_evidence=(
            ("Debugger integration, stack traces, symbol resolution, and crash-dump "
             "support with direct current implementation evidence in the hosted "
             "toolchain."),
        ),
        non_claims=(
            ("Hosted debug tooling does not provide kernel or userspace crash "
             "observability for an OS substrate."),
        ),
        owner_area="Developer Tooling",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-observability-hosted-telemetry"),
        name="Hosted-service profiling, tracing, metrics, and logs",
        group=OperationsGroup.OBSERVABILITY,
        scope=AssessmentScope.COMPILER_HOSTED,
        target_level=TargetLevel.T0_HOSTED_ADJACENCY,
        markers=(
            "profiling",
            "profiler",
            "tracing",
            "trace span",
            "metrics",
            "metric",
            "logging",
            "log output",
            "hosted observability",
            "service observability",
        ),
        authoritative_paths=("docs/support_matrix.md",),
        unsatisfied_category=GapCategory.VERIFICATION,
        requirement_refs=("9.1", "9.2"),
        acceptance_evidence=(
            ("Hosted-service profiling, tracing, metrics, and log tooling with "
             "direct current implementation evidence; scoped to hosted adjacency."),
        ),
        non_claims=(
            ("Hosted-service observability runs on the host OS and is not OS-substrate "
             "observability."),
        ),
        owner_area="Backend & Observability",
    ),
    # OS-substrate scope (Requirement 9.2).
    OperationsChecklistItem(
        capability_id=StableId("capability-observability-boot"),
        name="Boot observability",
        group=OperationsGroup.OBSERVABILITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        markers=(
            "boot observability",
            "early boot log",
            "boot diagnostics",
            "boot trace",
            "boot console log",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.1", "9.2"),
        acceptance_evidence=(
            ("Boot-stage observability owned by the Nebula boot chain with direct "
             "implementation evidence."),
        ),
        non_claims=("No Nebula-owned boot observability exists.",),
        owner_area="Boot & Kernel",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-observability-kernel"),
        name="Kernel observability",
        group=OperationsGroup.OBSERVABILITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        markers=(
            "kernel observability",
            "kernel log",
            "kernel trace",
            "kernel metrics",
            "kernel diagnostics",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.1", "9.2"),
        acceptance_evidence=(
            ("Kernel observability (logging, tracing, metrics) owned by a Nebula "
             "kernel with direct implementation evidence."),
        ),
        non_claims=("No Nebula kernel exists, so no kernel observability exists.",),
        owner_area="Boot & Kernel",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-observability-driver"),
        name="Driver observability",
        group=OperationsGroup.OBSERVABILITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        markers=(
            "driver observability",
            "driver log",
            "driver trace",
            "driver diagnostics",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.1", "9.2"),
        acceptance_evidence=(
            ("Driver observability owned by a Nebula driver model with direct "
             "implementation evidence."),
        ),
        non_claims=("No Nebula driver model exists, so no driver observability exists.",),
        owner_area="Drivers & Hardware",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-observability-userspace"),
        name="Userspace observability",
        group=OperationsGroup.OBSERVABILITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM,
        markers=(
            "userspace observability",
            "process observability",
            "userspace tracing",
            "userspace metrics",
            "userspace logging",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.1", "9.2"),
        acceptance_evidence=(
            ("Userspace observability owned by a Nebula isolated-userspace platform "
             "with direct implementation evidence."),
        ),
        non_claims=(
            ("No Nebula-owned isolated userspace exists, so no userspace "
             "observability exists."),
        ),
        owner_area="Userspace & Isolation",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-observability-kernel-user-correlation"),
        name="Kernel/user log and event correlation",
        group=OperationsGroup.OBSERVABILITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T5_OPERABLE_UNIVERSE_OS,
        markers=(
            "kernel/user correlation",
            "kernel-user correlation",
            "kernel user correlation",
            "log correlation",
            "cross-layer correlation",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.1", "9.2"),
        acceptance_evidence=(
            ("Correlated kernel and userspace observability across an operable "
             "Universe OS with direct implementation evidence."),
        ),
        non_claims=(
            ("No kernel or userspace layers exist, so no kernel/user observability "
             "correlation exists."),
        ),
        owner_area="Operations",
    ),
)


__all__ = ["OBSERVABILITY_CHECKLIST"]
