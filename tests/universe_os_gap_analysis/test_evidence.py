from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.universe_os_gap_analysis.test_adapters import _write_adapter_fixture
from tests.universe_os_gap_analysis.test_inventory import _revision
from tools.universe_os_gap_analysis import (
    ClaimInput,
    EvidenceBundle,
    EvidenceCollector,
    adapt_repository_evidence,
    collect_evidence,
    decide_status,
)
from tools.universe_os_gap_analysis.inventory import discover_source_inventory
from tools.universe_os_gap_analysis.models import (
    EvidenceKind,
    EvidenceRecord,
    EvidenceStatus,
    RevisionOrigin,
    TargetLevel,
    VerificationState,
)
from tools.universe_os_gap_analysis.serialization import stable_json_dumps


class StatusDecisionOrderTests(unittest.TestCase):
    def test_pathless_claim_is_unknown_even_when_plan_only(self) -> None:
        self.assertIs(
            decide_status(
                source_path=None,
                plan_only=True,
                negative_claim=False,
                audited_absence=False,
                proposed_status=EvidenceStatus.EXPERIMENTAL,
            ),
            EvidenceStatus.UNKNOWN,
        )

    def test_plan_only_text_is_planned(self) -> None:
        self.assertIs(
            decide_status(
                source_path="ROADMAP.md",
                plan_only=True,
                negative_claim=False,
                audited_absence=False,
                proposed_status=EvidenceStatus.EXPERIMENTAL,
            ),
            EvidenceStatus.PLANNED,
        )

    def test_unsupported_only_from_negative_or_audited_absence(self) -> None:
        for negative, audited in ((True, False), (False, True)):
            with self.subTest(negative=negative, audited=audited):
                self.assertIs(
                    decide_status(
                        source_path="docs/universeos/gate_registry.md",
                        plan_only=False,
                        negative_claim=negative,
                        audited_absence=audited,
                    ),
                    EvidenceStatus.UNSUPPORTED,
                )

    def test_bare_unsupported_proposal_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            decide_status(
                source_path="README.md",
                plan_only=False,
                negative_claim=False,
                audited_absence=False,
                proposed_status=EvidenceStatus.UNSUPPORTED,
            )

    def test_proposed_status_passes_through_and_defaults_to_unknown(self) -> None:
        self.assertIs(
            decide_status(
                source_path="README.md",
                plan_only=False,
                negative_claim=False,
                audited_absence=False,
                proposed_status=EvidenceStatus.EXPERIMENTAL,
            ),
            EvidenceStatus.EXPERIMENTAL,
        )
        self.assertIs(
            decide_status(
                source_path="README.md",
                plan_only=False,
                negative_claim=False,
                audited_absence=False,
            ),
            EvidenceStatus.UNKNOWN,
        )


class ClaimInputTests(unittest.TestCase):
    def test_status_property_uses_decision_order(self) -> None:
        candidate = ClaimInput(
            claim_key="plan:ROADMAP.md",
            claim="Roadmap plan at ROADMAP.md.",
            evidence_kind=EvidenceKind.SPECIFICATION,
            origin=RevisionOrigin.CURRENT_WORKTREE,
            source_path="ROADMAP.md",
            plan_only=True,
        )
        self.assertIs(candidate.status, EvidenceStatus.PLANNED)

    def test_pathless_candidate_status_is_unknown(self) -> None:
        candidate = ClaimInput(
            claim_key="floating",
            claim="A claim without a verifiable path.",
            evidence_kind=EvidenceKind.SOURCE,
            origin=RevisionOrigin.CURRENT_WORKTREE,
            source_path=None,
        )
        self.assertIs(candidate.status, EvidenceStatus.UNKNOWN)


class EvidenceCollectorFixtureTests(unittest.TestCase):
    def _collect(self, clean: bool = False) -> EvidenceBundle:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            revision = _revision(clean=clean)
            inventory = discover_source_inventory(root, revision)
            bundle = adapt_repository_evidence(root, inventory)
            return collect_evidence(revision, inventory, bundle)

    def test_every_record_is_complete_and_singly_classified(self) -> None:
        result = self._collect()
        self.assertTrue(result.records)
        for record in result.records:
            self.assertIsInstance(record, EvidenceRecord)
            self.assertIsInstance(record.status, EvidenceStatus)
            self.assertTrue(str(record.source_path))
            self.assertTrue(record.claim_key)
            self.assertTrue(record.claim)
            self.assertNotIn(record.id, record.related_evidence_ids)

    def test_gate_and_mapping_share_claim_key_and_are_cross_linked(self) -> None:
        result = self._collect()
        group = result.records_for("gate:UOS-DOC-001")
        # Gate definition, source-doc mapping, and declared test definition are
        # preserved as distinct, cross-linked evidence records.
        self.assertEqual(len(group), 3)
        source_paths = {str(record.source_path) for record in group}
        self.assertEqual(
            source_paths,
            {
                "docs/universeos/gate_registry.md",
                "docs/universeos/architecture.md",
                "tests/cases/test/TST-001-sample/case.toml",
            },
        )
        # Each sibling references the other, losslessly preserving the evidence set.
        ids = {record.id for record in group}
        for record in group:
            self.assertEqual(set(record.related_evidence_ids), ids - {record.id})
        gate_record = next(
            r for r in group if str(r.source_path) == "docs/universeos/gate_registry.md"
        )
        self.assertIs(gate_record.status, EvidenceStatus.EXPERIMENTAL)

        mapped_document = next(
            r
            for r in group
            if str(r.source_path) == "docs/universeos/architecture.md"
        )
        self.assertIs(
            mapped_document.evidence_kind, EvidenceKind.SPECIFICATION
        )
        declared_case = next(
            r
            for r in group
            if r.evidence_kind is EvidenceKind.TEST_DEFINITION
        )
        self.assertEqual(declared_case.location.value, "TST-001-sample")
        self.assertIs(declared_case.verification_state, VerificationState.NOT_RUN)

    def test_only_exact_bound_current_source_gets_experimental_scope(self) -> None:
        result = self._collect()
        compiler = result.records_for("source:frontend/compiler.cpp")
        self.assertEqual(len(compiler), 1)
        self.assertIs(compiler[0].status, EvidenceStatus.EXPERIMENTAL)
        self.assertEqual(
            tuple(str(ref) for ref in compiler[0].scope.capability_ids),
            ("domain-fixture",),
        )
        self.assertEqual(
            compiler[0].scope.target_levels,
            (TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,),
        )

        unbound_runtime = result.records_for("source:runtime/runtime.hpp")
        self.assertEqual(len(unbound_runtime), 1)
        self.assertIs(unbound_runtime[0].status, EvidenceStatus.UNKNOWN)
        self.assertEqual(unbound_runtime[0].scope.capability_ids, ())

    def test_artifact_metadata_remains_descriptive_and_unscoped(self) -> None:
        result = self._collect()
        artifact = result.records_for(
            "artifact:executable:compiler.out.nebmeta"
        )
        self.assertEqual(len(artifact), 1)
        self.assertIs(artifact[0].evidence_kind, EvidenceKind.ARTIFACT)
        self.assertIs(artifact[0].status, EvidenceStatus.UNKNOWN)
        self.assertEqual(artifact[0].scope.capability_ids, ())
        self.assertEqual(artifact[0].scope.target_levels, ())
        self.assertEqual(artifact[0].limitations, ())
        self.assertIs(artifact[0].verification_state, VerificationState.NOT_RUN)

    def test_gate_non_claim_is_unsupported(self) -> None:
        result = self._collect()
        group = result.records_for("non-claim:gate:UOS-DOC-001")
        self.assertEqual(len(group), 1)
        self.assertIs(group[0].status, EvidenceStatus.UNSUPPORTED)
        self.assertIs(group[0].evidence_kind, EvidenceKind.NON_CLAIM)

    def test_roadmap_and_rfc_are_planned_with_paths(self) -> None:
        result = self._collect()
        planned = [r for r in result.records if r.status is EvidenceStatus.PLANNED]
        planned_paths = {str(r.source_path) for r in planned}
        self.assertIn("ROADMAP.md", planned_paths)
        self.assertIn("rfcs/0001-feature.md", planned_paths)

    def test_example_evidence_is_hosted_adjacency(self) -> None:
        result = self._collect()
        examples = [r for r in result.records if r.evidence_kind is EvidenceKind.EXAMPLE]
        self.assertTrue(examples)
        for record in examples:
            self.assertEqual(record.scope.target_levels, (TargetLevel.T0_HOSTED_ADJACENCY,))

    def test_release_workflow_test_and_artifact_records_are_present(self) -> None:
        result = self._collect()
        kinds = {record.evidence_kind for record in result.records}
        self.assertIn(EvidenceKind.RELEASE, kinds)
        self.assertIn(EvidenceKind.WORKFLOW, kinds)
        self.assertIn(EvidenceKind.TEST_DEFINITION, kinds)
        self.assertIn(EvidenceKind.ARTIFACT, kinds)

    def test_current_worktree_origin_is_preserved(self) -> None:
        result = self._collect(clean=False)
        origins = {record.origin for record in result.records}
        self.assertIn(RevisionOrigin.CURRENT_WORKTREE, origins)
        # No record fabricated a tagged-release origin from worktree evidence.
        self.assertNotIn(RevisionOrigin.TAGGED_RELEASE, origins)

    def test_collection_is_deterministic(self) -> None:
        first = stable_json_dumps(self._collect().records)
        second = stable_json_dumps(self._collect().records)
        self.assertEqual(first, second)


class EvidenceDeduplicationTests(unittest.TestCase):
    def _bundle(self, inputs: list[ClaimInput]) -> EvidenceBundle:
        collector = EvidenceCollector()
        revision_ref = collector  # placeholder; use internal normalize via a stub
        return collector._normalize(inputs, __import__(
            "tools.universe_os_gap_analysis.identifiers", fromlist=["reference"]
        ).reference("revision-test"))

    def test_exact_duplicates_collapse_but_distinct_sources_are_linked(self) -> None:
        shared = dict(
            claim_key="gate:UOS-DOC-001",
            claim="Gate UOS-DOC-001.",
            evidence_kind=EvidenceKind.SPECIFICATION,
            origin=RevisionOrigin.CURRENT_WORKTREE,
        )
        duplicate_a = ClaimInput(source_path="docs/universeos/gate_registry.md", **shared)
        duplicate_b = ClaimInput(source_path="docs/universeos/gate_registry.md", **shared)
        distinct = ClaimInput(
            claim_key="gate:UOS-DOC-001",
            claim="Mapping source.",
            evidence_kind=EvidenceKind.SOURCE,
            origin=RevisionOrigin.CURRENT_WORKTREE,
            source_path="docs/universeos/architecture.md",
        )
        result = self._bundle([duplicate_a, duplicate_b, distinct])
        group = result.records_for("gate:UOS-DOC-001")
        # The exact duplicate collapses; the distinct source is preserved.
        self.assertEqual(len(group), 2)
        ids = {record.id for record in group}
        for record in group:
            self.assertEqual(set(record.related_evidence_ids), ids - {record.id})


if __name__ == "__main__":
    unittest.main()
