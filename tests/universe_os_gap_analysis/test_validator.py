"""Core tests for the fail-closed assessment publish validator.

The fixture represents one supported hosted capability and one absent kernel
capability. Its positive score is backed by direct, validated, capability- and
target-scoped evidence; the zero score deliberately has no evidence.

The cases cover:

* bound revision and inventory completeness;
* evidence, domain, gate, gap, and conclusion reference resolution;
* capability-matrix parity and the six target levels;
* conflict and trust-assumption handling;
* Hard-Gate graph integrity; and
* the OS-substrate zero-score contract.

Detailed adversarial evidence-qualification cases live in the dedicated
``test_validator_evidence_support`` module so this legacy module does not grow
beyond its reviewed size ceiling.
All cases exercise canonical model objects without mocks.
"""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from tools.universe_os_gap_analysis.identifiers import StableId
from tools.universe_os_gap_analysis.inventory import REQUIRED_SOURCE_CATEGORIES
from tools.universe_os_gap_analysis.models import (
    AssessmentModel,
    AssessmentRevision,
    CapabilityAssessment,
    CapabilityDomain,
    ConfidenceRating,
    EvidenceConflict,
    EvidenceKind,
    EvidenceRecord,
    EvidenceScope,
    EvidenceStatus,
    ExcludedPath,
    ExecutionState,
    GapCategory,
    GapEntry,
    HardGate,
    LocationKind,
    MaturityScore,
    ObservedConclusion,
    Recommendation,
    RevisionOrigin,
    Severity,
    SourceCategory,
    SourceInventoryEntry,
    SourceLocation,
    TargetLevel,
    ValidationResult,
    VerificationState,
)
from tools.universe_os_gap_analysis.validator import (
    AssessmentValidator,
    validate_assessment_model,
)

_README_PATH = "README.md"
_README_ANCHOR = "Current Boundary"
_SPEC_PATH = "spec/language_core.md"
_SPEC_ANCHOR = "Overview"


def _codes(result: ValidationResult) -> set[str]:
    return {finding.code for finding in result.findings}


def _revision() -> AssessmentRevision:
    return AssessmentRevision(
        schema_version="1",
        commit_id="0" * 40,
        branch="main",
        version="1.0.0",
        describe="v1.0.0",
        tags=(),
        worktree_clean=True,
        assessed_at_utc=datetime(2024, 1, 1, tzinfo=timezone.utc),
        fingerprint_algorithm="sha256-length-prefixed",
        worktree_fingerprint="f" * 64,
        tracked_diff_hash="0" * 64,
        untracked_path_set_hash="0" * 64,
        excluded_paths=(
            ExcludedPath(
                path="out/assessment.json",
                reason="assessment output directory",
                rule_version="1",
            ),
        ),
        repository_root_id=StableId("repo-root"),
    )


def _inventory() -> tuple[SourceInventoryEntry, ...]:
    """One inventory entry per required category, covering the evidence paths."""

    entries: list[SourceInventoryEntry] = []
    for index, category in enumerate(
        sorted(REQUIRED_SOURCE_CATEGORIES, key=lambda item: item.value)
    ):
        if category is SourceCategory.README:
            path, anchor = _README_PATH, _README_ANCHOR
        elif category is SourceCategory.SPECIFICATION:
            path, anchor = _SPEC_PATH, _SPEC_ANCHOR
        else:
            path, anchor = f"inv/entry_{index}.txt", f"anchor-{index}"
        entries.append(
            SourceInventoryEntry(
                id=StableId(f"inv-{index}"),
                category=category,
                path=path,
                revision_origin=RevisionOrigin.COMMITTED_REVISION,
                inspected=True,
                execution_state=ExecutionState.NOT_RUN,
                content_hash="a" * 64,
                stable_anchors=(anchor,),
            )
        )
    return tuple(entries)


def _record(
    *,
    record_id: str,
    source_path: str,
    anchor: str,
    claim: str = "The hosted CLI builds and runs on supported hosts.",
) -> EvidenceRecord:
    return EvidenceRecord(
        id=StableId(record_id),
        claim_key=record_id,
        claim=claim,
        status=EvidenceStatus.COMPILER_TOOLING_GA,
        source_path=source_path,
        location=SourceLocation(kind=LocationKind.HEADING, value=anchor),
        revision_ref="revision-test",
        origin=RevisionOrigin.COMMITTED_REVISION,
        evidence_kind=EvidenceKind.SOURCE,
        confidence=ConfidenceRating.HIGH,
        scope=EvidenceScope(
            capability_ids=("domain-hosted",),
            target_levels=(TargetLevel.T0_HOSTED_ADJACENCY,),
        ),
        limitations=(),
        trust_assumptions=(),
        verification_state=VerificationState.VALIDATED,
    )


def _hosted_domain() -> CapabilityDomain:
    return CapabilityDomain(
        id=StableId("domain-hosted"),
        name="Hosted CLI",
        target_level=TargetLevel.T0_HOSTED_ADJACENCY,
        description="Hosted CLI tooling on a host OS.",
        mandatory_for_target=True,
        evidence_ids=("ev-hosted",),
        gap_ids=("gap-hosted",),
        dependency_gate_ids=("gate-hosted",),
    )


def _kernel_domain() -> CapabilityDomain:
    return CapabilityDomain(
        id=StableId("domain-kernel"),
        name="Kernel scheduler",
        target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        description="Kernel scheduler with no direct implementation evidence.",
        mandatory_for_target=True,
    )


def _hosted_assessment(
    *, raw: MaturityScore = MaturityScore.REPEATABLE_REPOSITORY_IMPLEMENTATION,
    effective: MaturityScore = MaturityScore.REPEATABLE_REPOSITORY_IMPLEMENTATION,
    evidence_ids: tuple[str, ...] = ("ev-hosted",),
) -> CapabilityAssessment:
    return CapabilityAssessment(
        domain_id="domain-hosted",
        raw_score=raw,
        effective_score=effective,
        confidence=ConfidenceRating.HIGH,
        evidence_status=EvidenceStatus.COMPILER_TOOLING_GA,
        evidence_ids=evidence_ids,
        limitations=(),
        next_hard_gate_id="gate-hosted",
        blocking_dependency_ids=(),
        rationale="Repeatable repository-local hosted CLI implementation.",
    )


def _kernel_assessment(
    *, raw: MaturityScore = MaturityScore.ABSENT,
    effective: MaturityScore = MaturityScore.ABSENT,
    evidence_ids: tuple[str, ...] = (),
) -> CapabilityAssessment:
    return CapabilityAssessment(
        domain_id="domain-kernel",
        raw_score=raw,
        effective_score=effective,
        confidence=ConfidenceRating.LOW,
        evidence_status=EvidenceStatus.UNSUPPORTED,
        evidence_ids=evidence_ids,
        limitations=("No direct implementation evidence.",),
        next_hard_gate_id="gate-kernel",
        blocking_dependency_ids=(),
        rationale="No direct implementation evidence, fixed at maturity 0.",
    )


def _hosted_gate() -> HardGate:
    return HardGate(
        id=StableId("gate-hosted"),
        title="Hosted CLI gate",
        target_level=TargetLevel.T0_HOSTED_ADJACENCY,
        status=EvidenceStatus.COMPILER_TOOLING_GA,
        maturity_score=MaturityScore.REPEATABLE_REPOSITORY_IMPLEMENTATION,
        dependency_ids=(),
        blocking_domain_ids=(),
        evidence_ids=("ev-hosted",),
        acceptance_evidence=("Hosted CLI builds on supported hosts.",),
        non_claims=(),
        owner_area="Tooling",
    )


def _kernel_gate() -> HardGate:
    return HardGate(
        id=StableId("gate-kernel"),
        title="Kernel scheduler gate",
        target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        status=EvidenceStatus.UNSUPPORTED,
        maturity_score=MaturityScore.ABSENT,
        dependency_ids=("gate-hosted",),
        blocking_domain_ids=(),
        evidence_ids=(),
        acceptance_evidence=("A reproducible kernel scheduler.",),
        non_claims=("No kernel scheduler exists.",),
        owner_area="Kernel",
    )


def _gap() -> GapEntry:
    return GapEntry(
        id=StableId("gap-hosted"),
        title="Hosted CLI compatibility governance gap",
        primary_category=GapCategory.VERIFICATION,
        secondary_categories=(),
        domain_ids=("domain-hosted",),
        current_status=EvidenceStatus.COMPILER_TOOLING_GA,
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        severity=Severity.MEDIUM,
        dependencies=(),
        acceptance_evidence=("A published compatibility policy.",),
        recommended_owner_area="Tooling",
        dependency_criticality=1,
        safety_impact=0,
        claim_risk=1,
        target_unblock_value=1,
        observed_fact="The hosted CLI has no compatibility policy.",
        recommendation="Publish and verify a compatibility policy.",
    )


def build_valid_model() -> AssessmentModel:
    """Assemble a complete, internally consistent model that must validate."""

    ev_hosted = _record(
        record_id="ev-hosted", source_path=_README_PATH, anchor=_README_ANCHOR
    )
    ev_spec = _record(
        record_id="ev-spec",
        source_path=_SPEC_PATH,
        anchor=_SPEC_ANCHOR,
        claim="The language core specification documents the current pipeline.",
    )
    conflict = EvidenceConflict(
        id=StableId("conflict-1"),
        claim_key="pipeline description",
        evidence_ids=("ev-hosted", "ev-spec"),
        incompatible_values=("hosted", "freestanding"),
        locations=(
            SourceLocation(kind=LocationKind.HEADING, value=_README_ANCHOR),
            SourceLocation(kind=LocationKind.HEADING, value=_SPEC_ANCHOR),
        ),
        blocking=False,
    )
    return AssessmentModel(
        revision=_revision(),
        source_inventory=_inventory(),
        evidence_records=(ev_hosted, ev_spec),
        conflicts=(conflict,),
        target_levels=tuple(TargetLevel),
        domains=(_hosted_domain(), _kernel_domain()),
        assessments=(_hosted_assessment(), _kernel_assessment()),
        gaps=(_gap(),),
        hard_gates=(_hosted_gate(), _kernel_gate()),
        assumptions=("The host toolchain is a production dependency.",),
        non_claims=("No kernel, driver, or freestanding runtime exists.",),
        observed_conclusions=(
            ObservedConclusion(
                id=StableId("conclusion-1"),
                text="Nebula is a hosted language and tooling foundation.",
                evidence_ids=("ev-hosted",),
            ),
        ),
        recommendations=(
            Recommendation(
                id=StableId("rec-1"),
                text="Publish a compatibility policy before depending on the CLI.",
                related_gap_ids=("gap-hosted",),
            ),
        ),
    )


class ValidAssessmentModelTests(unittest.TestCase):
    def test_complete_model_is_valid_with_no_findings(self) -> None:
        result = validate_assessment_model(build_valid_model())
        self.assertTrue(result.valid, msg=f"unexpected findings: {result.findings}")
        self.assertEqual(result.findings, ())

    def test_convenience_and_class_entry_points_agree(self) -> None:
        model = build_valid_model()
        self.assertEqual(
            validate_assessment_model(model),
            AssessmentValidator().validate(model),
        )

    def test_rejects_non_model_input(self) -> None:
        with self.assertRaises(TypeError):
            validate_assessment_model(object())  # type: ignore[arg-type]


def load_tests(
    loader: unittest.TestLoader,
    tests: unittest.TestSuite,
    pattern: str | None,
) -> unittest.TestSuite:
    """Include split fail-closed cases in direct and discovery-based runs."""

    del pattern
    from . import validator_fail_closed_cases

    tests.addTests(loader.loadTestsFromModule(validator_fail_closed_cases))
    return tests


if __name__ == "__main__":
    unittest.main()
