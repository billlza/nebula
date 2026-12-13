"""Declarative reliability capability specifications."""

from __future__ import annotations

from ..identifiers import StableId
from ..models import GapCategory, TargetLevel
from ._operations_types import (
    AssessmentScope,
    OperationsChecklistItem,
    OperationsGroup,
)

RELIABILITY_CHECKLIST: tuple[OperationsChecklistItem, ...] = (
    OperationsChecklistItem(
        capability_id=StableId("capability-reliability-bounded-execution"),
        name="Bounded execution",
        group=OperationsGroup.RELIABILITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        markers=(
            "bounded execution",
            "bounded time",
            "execution bound",
            "resource bound",
            "worst-case execution",
        ),
        authoritative_paths=("docs/universeos/no_std_runtime.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.4",),
        acceptance_evidence=(
            ("A bounded-execution guarantee for the freestanding substrate with "
             "direct implementation evidence."),
        ),
        non_claims=("No bounded-execution guarantee exists for a freestanding substrate.",),
        owner_area="Freestanding Runtime",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-reliability-containment"),
        name="Fault containment",
        group=OperationsGroup.RELIABILITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM,
        markers=(
            "fault containment",
            "failure containment",
            "containment",
            "blast radius",
            "fault isolation",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.4",),
        acceptance_evidence=(
            ("A fault-containment mechanism enforced by an OS isolation boundary with "
             "direct implementation evidence."),
        ),
        non_claims=("No OS-enforced fault-containment mechanism exists.",),
        owner_area="Userspace & Isolation",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-reliability-transactionality"),
        name="Transactionality",
        group=OperationsGroup.RELIABILITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM,
        markers=(
            "transactionality",
            "transactional",
            "atomic transaction",
            "transaction rollback",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.4",),
        acceptance_evidence=(
            ("Transactional state updates for OS storage/state with direct "
             "implementation evidence."),
        ),
        non_claims=("No Nebula-owned transactional state mechanism exists.",),
        owner_area="System Services",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-reliability-crash-consistency"),
        name="Crash consistency",
        group=OperationsGroup.RELIABILITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM,
        markers=(
            "crash consistency",
            "crash-consistent",
            "crash recovery",
            "journaling",
            "write-ahead log",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.4",),
        acceptance_evidence=(
            ("A crash-consistency guarantee for OS storage/state with direct "
             "implementation evidence."),
        ),
        non_claims=("No Nebula-owned crash-consistency guarantee exists.",),
        owner_area="System Services",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-reliability-power-loss"),
        name="Power-loss durability",
        group=OperationsGroup.RELIABILITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM,
        markers=(
            "power-loss",
            "power loss",
            "power failure",
            "durability across power",
            "sudden power",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.4",),
        acceptance_evidence=(
            ("A power-loss durability guarantee for OS storage with direct "
             "implementation evidence."),
        ),
        non_claims=("No Nebula-owned power-loss durability guarantee exists.",),
        owner_area="System Services",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-reliability-deterministic-rebuild"),
        name="Deterministic / reproducible rebuild",
        group=OperationsGroup.RELIABILITY,
        scope=AssessmentScope.COMPILER_HOSTED,
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        markers=(
            "deterministic rebuild",
            "deterministic build",
            "reproducible build",
            "reproducible rebuild",
            "bit-for-bit",
        ),
        authoritative_paths=("tests/README.md", ".github/workflows/release.yml"),
        unsatisfied_category=GapCategory.VERIFICATION,
        requirement_refs=("9.4", "9.5"),
        acceptance_evidence=(
            ("A deterministic/reproducible rebuild with direct current implementation "
             "evidence, and every trust assumption (trusted tools, cooperative "
             "descendants, caller-controlled directories, host security services) "
             "recorded as a limitation."),
        ),
        non_claims=(
            ("Reproducible-build evidence is scoped to the hosted toolchain and "
             "depends on its recorded trust assumptions."),
        ),
        owner_area="Release Engineering",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-reliability-recovery"),
        name="Recovery behavior",
        group=OperationsGroup.RELIABILITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T5_OPERABLE_UNIVERSE_OS,
        markers=(
            "recovery behavior",
            "system recovery",
            "automated recovery",
            "self-healing",
            "recovery orchestration",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.4",),
        acceptance_evidence=(
            ("Operable recovery behavior for the OS platform with direct "
             "implementation evidence."),
        ),
        non_claims=("No Nebula-owned OS recovery behavior exists.",),
        owner_area="Operations",
    ),
)


__all__ = ["RELIABILITY_CHECKLIST"]
