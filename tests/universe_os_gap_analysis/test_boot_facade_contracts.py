"""Public facade and pickle contracts for the split boot evaluator."""

from __future__ import annotations

import pickle
import unittest

from tools.universe_os_gap_analysis.evaluators import (
    boot,
    boot_evaluation,
    boot_specs,
    boot_types,
)
from tools.universe_os_gap_analysis.evidence import EvidenceBundle


_EMPTY_BUNDLE = EvidenceBundle(records=(), by_claim_key={})


class BootFacadeCompatibilityTests(unittest.TestCase):
    def test_facade_reexports_canonical_types_catalog_and_entry_points(self) -> None:
        canonical_types = {
            "BootStageKind": boot_types.BootStageKind,
            "BootGateSpec": boot_types.BootGateSpec,
            "BootStageAssessment": boot_types.BootStageAssessment,
            "BootEvaluation": boot_evaluation.BootEvaluation,
            "BootEvaluator": boot_evaluation.BootEvaluator,
        }
        for name, canonical_type in canonical_types.items():
            with self.subTest(name=name):
                self.assertIs(getattr(boot, name), canonical_type)

        self.assertIs(boot.BOOT_CHAIN_SPECS, boot_specs.BOOT_CHAIN_SPECS)
        self.assertEqual(
            boot.BRANCH_BACKEND_BOOTSTRAP,
            boot_specs.BRANCH_BACKEND_BOOTSTRAP,
        )
        self.assertEqual(
            boot.BRANCH_BOOT_TOOLCHAIN,
            boot_specs.BRANCH_BOOT_TOOLCHAIN,
        )
        self.assertEqual(boot.JOIN_GATE_KEY, boot_specs.JOIN_GATE_KEY)
        self.assertIs(boot.evaluate_boot, boot_evaluation.evaluate_boot)

    def test_historical_public_imports_remain_available(self) -> None:
        expected = {
            "BOOT_CHAIN_SPECS",
            "BRANCH_BACKEND_BOOTSTRAP",
            "BRANCH_BOOT_TOOLCHAIN",
            "BootEvaluation",
            "BootEvaluator",
            "BootGateSpec",
            "BootStageAssessment",
            "BootStageKind",
            "CapabilityDomain",
            "Enum",
            "EvidenceBundle",
            "EvidenceRecord",
            "EvidenceStatus",
            "GapCategory",
            "GapEntry",
            "GuardedEvidence",
            "HardGate",
            "Iterable",
            "JOIN_GATE_KEY",
            "Mapping",
            "MaturityScore",
            "ReferenceId",
            "SHORTEST_EVIDENCE_PATH_TEMPLATE",
            "Severity",
            "StableId",
            "TargetLevel",
            "dataclass",
            "evaluate_boot",
            "guard_evidence",
            "is_admitted_implementation",
            "reference",
            "stable_id",
        }
        self.assertLessEqual(expected, set(vars(boot)))

    def test_moved_types_and_entry_point_keep_historical_module_identity(self) -> None:
        for public_type in (
            boot.BootStageKind,
            boot.BootGateSpec,
            boot.BootStageAssessment,
            boot.BootEvaluation,
            boot.BootEvaluator,
        ):
            with self.subTest(public_type=public_type.__name__):
                self.assertEqual(public_type.__module__, boot.__name__)
        self.assertEqual(boot.evaluate_boot.__module__, boot.__name__)

    def test_evaluation_and_catalog_round_trip_through_historical_pickle_paths(
        self,
    ) -> None:
        result = boot.evaluate_boot(_EMPTY_BUNDLE)
        restored = pickle.loads(pickle.dumps(result, protocol=4))
        self.assertIs(type(restored), boot.BootEvaluation)
        self.assertEqual(restored, result)

        restored_specs = pickle.loads(
            pickle.dumps(boot.BOOT_CHAIN_SPECS, protocol=4)
        )
        self.assertEqual(restored_specs, boot.BOOT_CHAIN_SPECS)
        self.assertTrue(
            all(type(spec) is boot.BootGateSpec for spec in restored_specs)
        )


if __name__ == "__main__":
    unittest.main()
