"""Compatibility contracts for the split canonical model facade."""

from __future__ import annotations

import hashlib
import inspect
import pickle
import unittest
from datetime import datetime, timezone

from tools.universe_os_gap_analysis import model_assessment, model_enums
from tools.universe_os_gap_analysis import model_evidence, model_revision
from tools.universe_os_gap_analysis import models as facade
from tools.universe_os_gap_analysis.serialization import stable_json_bytes


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.models"
_PUBLIC_TYPE_NAMES = (
    "AssessmentModel",
    "AssessmentRevision",
    "CapabilityAssessment",
    "CapabilityDomain",
    "ClosedStrEnum",
    "CommittedRevisionAxis",
    "ConfidenceRating",
    "CurrentWorktreeAxis",
    "EvidenceConflict",
    "EvidenceKind",
    "EvidenceRecord",
    "EvidenceScope",
    "EvidenceStatus",
    "ExcludedPath",
    "ExecutionState",
    "FindingSeverity",
    "GapCategory",
    "GapEntry",
    "HardGate",
    "LocationKind",
    "MaturityScore",
    "ObservedConclusion",
    "Ownership",
    "Recommendation",
    "RevisionEvidenceAxes",
    "RevisionOrigin",
    "Severity",
    "SourceCategory",
    "SourceInventoryEntry",
    "SourceLocation",
    "TagBinding",
    "TaggedReleaseAxis",
    "TargetLevel",
    "ValidationFinding",
    "ValidationResult",
    "VerificationState",
)
_EXPECTED_PUBLIC_NAMES = {
    "Any",
    "AssessmentModel",
    "AssessmentRevision",
    "CapabilityAssessment",
    "CapabilityDomain",
    "ClosedStrEnum",
    "CommittedRevisionAxis",
    "ConfidenceRating",
    "CurrentWorktreeAxis",
    "Enum",
    "EvidenceConflict",
    "EvidenceKind",
    "EvidenceRecord",
    "EvidenceScope",
    "EvidenceStatus",
    "ExcludedPath",
    "ExecutionState",
    "FindingSeverity",
    "GapCategory",
    "GapEntry",
    "HardGate",
    "IntEnum",
    "Iterable",
    "LocationKind",
    "MaturityScore",
    "ObservedConclusion",
    "Ownership",
    "Recommendation",
    "ReferenceId",
    "RepositoryPath",
    "RevisionEvidenceAxes",
    "RevisionOrigin",
    "Severity",
    "SourceCategory",
    "SourceInventoryEntry",
    "SourceLocation",
    "StableId",
    "TEnum",
    "TagBinding",
    "TaggedReleaseAxis",
    "TargetLevel",
    "TypeVar",
    "ValidationFinding",
    "ValidationResult",
    "VerificationState",
    "annotations",
    "dataclass",
    "datetime",
    "field",
    "reference",
}
_TYPE_PICKLE_SHA256 = {
    4: "78f2d8f96f1002a264b46989ec643e4f1bd0e4ab933bdca17fb8bcef1534e59f",
    5: "4b186b18c6d92fa5db8ec3746ab9ed1f00fd8814b41a6646eb834b7099c50a02",
}


class ModelFacadeContractTests(unittest.TestCase):
    def test_public_namespace_matches_the_pre_split_facade(self) -> None:
        public_names = {name for name in vars(facade) if not name.startswith("_")}
        self.assertEqual(public_names, _EXPECTED_PUBLIC_NAMES)
        self.assertEqual(facade.TEnum.__module__, _PUBLIC_MODULE)

    def test_internal_definitions_are_the_exact_facade_objects(self) -> None:
        owners = {
            model_enums: (
                "ClosedStrEnum", "EvidenceStatus", "TargetLevel", "MaturityScore",
                "ConfidenceRating", "GapCategory", "ExecutionState",
                "VerificationState", "LocationKind", "RevisionOrigin",
                "EvidenceKind", "Ownership", "Severity", "FindingSeverity",
                "SourceCategory",
            ),
            model_revision: (
                "TagBinding", "TaggedReleaseAxis", "CommittedRevisionAxis",
                "CurrentWorktreeAxis", "RevisionEvidenceAxes", "ExcludedPath",
                "AssessmentRevision",
            ),
            model_evidence: (
                "SourceLocation", "EvidenceScope", "SourceInventoryEntry",
                "EvidenceRecord", "EvidenceConflict",
            ),
            model_assessment: (
                "CapabilityDomain", "CapabilityAssessment", "GapEntry", "HardGate",
                "ObservedConclusion", "Recommendation", "ValidationFinding",
                "ValidationResult", "AssessmentModel",
            ),
        }
        for owner, names in owners.items():
            for name in names:
                with self.subTest(owner=owner.__name__, name=name):
                    public_type = getattr(facade, name)
                    self.assertIs(public_type, getattr(owner, name))
                    self.assertEqual(public_type.__module__, _PUBLIC_MODULE)
                    self.assertEqual(public_type.__qualname__, name)
                    expected_repr = (
                        f"<enum '{name}'>"
                        if issubclass(public_type, facade.Enum)
                        else f"<class '{_PUBLIC_MODULE}.{name}'>"
                    )
                    self.assertEqual(repr(public_type), expected_repr)

    def test_dataclass_owned_method_modules_remain_on_the_facade(self) -> None:
        for name in _PUBLIC_TYPE_NAMES:
            public_type = getattr(facade, name)
            if not hasattr(public_type, "__dataclass_fields__"):
                continue
            for method_name in (
                "__init__", "__repr__", "__eq__", "__setattr__", "__delattr__",
                "__post_init__",
            ):
                attribute = getattr(public_type, method_name, None)
                if inspect.isfunction(attribute):
                    with self.subTest(name=name, method=method_name):
                        self.assertEqual(attribute.__module__, _PUBLIC_MODULE)

    def test_protocol_four_and_five_keep_exact_type_pickle_contract(self) -> None:
        public_types = tuple(getattr(facade, name) for name in _PUBLIC_TYPE_NAMES)
        for protocol, expected_digest in _TYPE_PICKLE_SHA256.items():
            with self.subTest(protocol=protocol):
                payload = pickle.dumps(public_types, protocol=protocol)
                self.assertEqual(hashlib.sha256(payload).hexdigest(), expected_digest)
                restored = pickle.loads(payload)
                self.assertTrue(
                    all(actual is expected for actual, expected in zip(restored, public_types))
                )

    def test_model_pickle_repr_equality_and_stable_json_are_unchanged(self) -> None:
        model = _representative_model()
        self.assertEqual(
            hashlib.sha256(stable_json_bytes(model)).hexdigest(),
            "e6417ec367c3d1a1f4002a790f017042c1b1975278a8a28f76d7b93e94f813d7",
        )
        for protocol in (4, 5):
            with self.subTest(protocol=protocol):
                restored = pickle.loads(pickle.dumps(model, protocol=protocol))
                self.assertEqual(restored, model)
                self.assertEqual(repr(restored), repr(model))
                self.assertEqual(stable_json_bytes(restored), stable_json_bytes(model))

    def test_validation_errors_keep_the_existing_types_and_messages(self) -> None:
        with self.assertRaisesRegex(ValueError, "assessed_at_utc must be timezone-aware"):
            _revision(assessed_at_utc=datetime(2025, 1, 2, 3, 4, 5))
        with self.assertRaisesRegex(TypeError, "valid must be a bool"):
            facade.ValidationResult(valid=1)  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "maturity score must be an integer from 0 through 5"):
            facade.HardGate(
                id="gate-runtime",
                title="Runtime gate",
                target_level=facade.TargetLevel.T2_FREESTANDING_SUBSTRATE,
                status=facade.EvidenceStatus.PLANNED,
                maturity_score=True,  # type: ignore[arg-type]
                dependency_ids=(),
                blocking_domain_ids=("domain-runtime",),
                evidence_ids=(),
                acceptance_evidence=("Native runtime evidence",),
                non_claims=(),
                owner_area="runtime",
            )


def _revision(*, assessed_at_utc: datetime) -> facade.AssessmentRevision:
    return facade.AssessmentRevision(
        schema_version="1.0",
        commit_id="abc123",
        branch="feature/gap-analysis",
        version="1.0.0",
        describe="v1.0.0-dirty",
        tags=("v1.0.0",),
        worktree_clean=False,
        assessed_at_utc=assessed_at_utc,
        fingerprint_algorithm="sha256-length-prefixed-v1",
        worktree_fingerprint="worktree-hash",
        tracked_diff_hash="diff-hash",
        untracked_path_set_hash="paths-hash",
        excluded_paths=(
            facade.ExcludedPath(
                path="assessment/output",
                reason="prevents self-reference",
                rule_version="assessment-output-exclusion-v1",
            ),
        ),
        repository_root_id="repo-nebula",
    )


def _representative_model() -> facade.AssessmentModel:
    evidence = facade.EvidenceRecord(
        id="evidence-current-boundary",
        claim_key="compiler.pipeline",
        claim="Production compilation emits C++23.",
        status=facade.EvidenceStatus.COMPILER_TOOLING_GA,
        source_path="README.md",
        location=facade.SourceLocation(
            kind=facade.LocationKind.HEADING, value="Current Boundary"
        ),
        revision_ref="revision-current",
        origin=facade.RevisionOrigin.CURRENT_WORKTREE,
        evidence_kind=facade.EvidenceKind.SOURCE,
        confidence=facade.ConfidenceRating.MEDIUM,
        scope=facade.EvidenceScope(
            capability_ids=("domain-language",),
            target_levels=(facade.TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,),
            platforms=("macos", "linux"),
        ),
        limitations=("external host compiler required",),
        trust_assumptions=("trusted host compiler",),
        verification_state=facade.VerificationState.NOT_RUN,
    )
    gap = facade.GapEntry(
        id="gap-independent-backend",
        title="Independent backend is absent",
        primary_category=facade.GapCategory.LANGUAGE,
        secondary_categories=(facade.GapCategory.VERIFICATION,),
        domain_ids=("domain-language",),
        current_status=facade.EvidenceStatus.UNSUPPORTED,
        target_level=facade.TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        severity=facade.Severity.CRITICAL,
        dependencies=("gate-system-abi",),
        acceptance_evidence=("Cross-host backend contract",),
        recommended_owner_area="compiler",
        dependency_criticality=4,
        safety_impact=2,
        claim_risk=4,
        target_unblock_value=5,
        observed_fact="Generated C++ remains in the production path.",
        recommendation="Implement and verify an independent backend.",
    )
    return facade.AssessmentModel(
        revision=_revision(
            assessed_at_utc=datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        ),
        source_inventory=(
            facade.SourceInventoryEntry(
                id="inventory-readme",
                category=facade.SourceCategory.README,
                path="README.md",
                revision_origin=facade.RevisionOrigin.CURRENT_WORKTREE,
                inspected=True,
                execution_state=facade.ExecutionState.NOT_RUN,
                content_hash="readme-hash",
                stable_anchors=("Current Boundary",),
            ),
        ),
        evidence_records=(evidence,),
        target_levels=(facade.TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,),
        domains=(
            facade.CapabilityDomain(
                id="domain-language",
                name="Language platform",
                target_level=facade.TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
                description="Language and compiler independence.",
                mandatory_for_target=True,
                evidence_ids=(evidence.id,),
                gap_ids=(gap.id,),
                dependency_gate_ids=("gate-independent-backend",),
            ),
        ),
        assessments=(
            facade.CapabilityAssessment(
                domain_id="domain-language",
                raw_score=facade.MaturityScore.REPEATABLE_REPOSITORY_IMPLEMENTATION,
                effective_score=facade.MaturityScore.NARROW_EXPERIMENT,
                confidence=facade.ConfidenceRating.MEDIUM,
                evidence_status=facade.EvidenceStatus.COMPILER_TOOLING_GA,
                evidence_ids=(evidence.id,),
                limitations=("external host compiler required",),
                next_hard_gate_id="gate-independent-backend",
                blocking_dependency_ids=("gate-system-abi",),
                rationale="Repository evidence remains dependency-capped.",
            ),
        ),
        gaps=(gap,),
        hard_gates=(
            facade.HardGate(
                id="gate-independent-backend",
                title="Independent backend and bootstrap",
                target_level=facade.TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
                status=facade.EvidenceStatus.PLANNED,
                maturity_score=facade.MaturityScore.ABSENT,
                dependency_ids=("gate-system-abi",),
                blocking_domain_ids=("domain-language",),
                evidence_ids=(evidence.id,),
                acceptance_evidence=("Reproducible native output",),
                non_claims=("No backend independence is currently claimed",),
                owner_area="compiler",
            ),
        ),
        assumptions=("The host compiler is trusted",),
        non_claims=("No freestanding runtime is claimed",),
        observed_conclusions=(
            facade.ObservedConclusion(
                id="conclusion-current",
                text="The production compiler requires hosted tooling.",
                evidence_ids=(evidence.id,),
            ),
        ),
        recommendations=(
            facade.Recommendation(
                id="recommendation-backend",
                text="Define an independent backend acceptance gate.",
                related_gap_ids=(gap.id,),
            ),
        ),
        validation=facade.ValidationResult(valid=True),
    )


if __name__ == "__main__":
    unittest.main()
