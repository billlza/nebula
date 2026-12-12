"""Compatibility and exact-output tests for the split evidence facade."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

import tools.universe_os_gap_analysis as package_api
from tests.universe_os_gap_analysis.test_adapters import _write_adapter_fixture
from tests.universe_os_gap_analysis.test_execution_evidence import (
    _execution_evidence,
)
from tests.universe_os_gap_analysis.test_inventory import _revision
from tools.universe_os_gap_analysis import evidence as facade
from tools.universe_os_gap_analysis.evidence_core import (
    ClaimInput as CoreClaimInput,
    EvidenceBundle as CoreEvidenceBundle,
    EvidenceConflictDetector as CoreEvidenceConflictDetector,
    decide_status as core_decide_status,
    detect_evidence_conflicts as core_detect_evidence_conflicts,
)
from tools.universe_os_gap_analysis.evidence_inputs import build_claim_inputs
from tools.universe_os_gap_analysis.evidence_normalization import normalize_evidence
from tools.universe_os_gap_analysis.identifiers import reference, stable_id
from tools.universe_os_gap_analysis.inventory import discover_source_inventory
from tools.universe_os_gap_analysis.models import EvidenceKind, RevisionOrigin
from tools.universe_os_gap_analysis.serialization import stable_json_dumps


class EvidenceFacadeCompatibilityTests(unittest.TestCase):
    def test_public_types_are_aliases_not_parallel_definitions(self) -> None:
        self.assertIs(facade.ClaimInput, CoreClaimInput)
        self.assertIs(facade.EvidenceBundle, CoreEvidenceBundle)
        self.assertIs(
            facade.EvidenceConflictDetector, CoreEvidenceConflictDetector
        )
        self.assertIs(facade.decide_status, core_decide_status)
        self.assertIs(
            facade.detect_evidence_conflicts,
            core_detect_evidence_conflicts,
        )
        self.assertIs(package_api.ClaimInput, facade.ClaimInput)
        self.assertIs(package_api.EvidenceBundle, facade.EvidenceBundle)
        self.assertIs(package_api.EvidenceCollector, facade.EvidenceCollector)
        self.assertIs(package_api.collect_evidence, facade.collect_evidence)
        self.assertEqual(
            facade.EvidenceCollector.__module__,
            "tools.universe_os_gap_analysis.evidence",
        )

    def test_facade_serialization_matches_split_pipeline_and_legacy_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            revision = _revision(clean=False)
            inventory = discover_source_inventory(root, revision)
            adapters = package_api.adapt_repository_evidence(root, inventory)
            execution = _execution_evidence(
                with_artifact=True, revision=revision
            )

            public_result = facade.collect_evidence(
                revision, inventory, adapters, (execution,)
            )
            revision_ref = reference(
                stable_id(
                    "revision",
                    revision.commit_id,
                    revision.worktree_fingerprint,
                )
            )
            split_result = normalize_evidence(
                build_claim_inputs(
                    revision, tuple(inventory), adapters, (execution,)
                ),
                revision_ref,
            )

        serialized = stable_json_dumps(public_result)
        self.assertEqual(serialized, stable_json_dumps(split_result))
        self.assertEqual(len(public_result.records), 26)
        self.assertEqual(
            hashlib.sha256(serialized.encode()).hexdigest(),
            "2020ab09fb116ed68a4271f475a77c84e887140a0645ed6f2025c56b565e066d",
        )

    def test_collector_keeps_fail_closed_input_errors(self) -> None:
        collector = facade.EvidenceCollector()
        revision = _revision(clean=False)
        with self.assertRaisesRegex(TypeError, "revision must"):
            collector.collect(object(), (), object())  # type: ignore[arg-type]
        with self.assertRaisesRegex(TypeError, "bundle must"):
            collector.collect(revision, (), object())  # type: ignore[arg-type]

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            inventory = discover_source_inventory(root, revision)
            adapters = package_api.adapt_repository_evidence(root, inventory)
            with self.assertRaisesRegex(TypeError, "inventory must contain"):
                collector.collect(revision, (object(),), adapters)  # type: ignore[arg-type]
            with self.assertRaisesRegex(TypeError, "execution_evidence must contain"):
                collector.collect(
                    revision, inventory, adapters, (object(),)  # type: ignore[arg-type]
                )

    def test_pathless_candidate_still_fails_before_record_emission(self) -> None:
        candidate = CoreClaimInput(
            claim_key="cap:pathless",
            claim="Pathless evidence remains non-serializable.",
            evidence_kind=EvidenceKind.SOURCE,
            origin=RevisionOrigin.CURRENT_WORKTREE,
            source_path=None,
        )
        with self.assertRaisesRegex(ValueError, "pathless claim 'cap:pathless'"):
            facade.EvidenceCollector._normalize(
                [candidate], reference("revision-pathless")
            )

if __name__ == "__main__":  # pragma: no cover
    unittest.main()
