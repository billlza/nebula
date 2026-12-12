"""Compatibility contracts for the split memory/concurrency evaluator."""

from __future__ import annotations

import hashlib
import pickle
import unittest

from tools.universe_os_gap_analysis.evaluators import (
    memory_concurrency_catalog,
    memory_concurrency_evaluation,
    memory_concurrency_safety,
    memory_concurrency_types,
)
from tools.universe_os_gap_analysis.evidence import EvidenceBundle
from tools.universe_os_gap_analysis.serialization import stable_json_dumps


_EMPTY_BUNDLE = EvidenceBundle(records=(), by_claim_key={})
_EMPTY_EVALUATION_SHA256 = (
    "b0b4b9f9570d44c9e721718dd6d5ff174c5b10101be7cd2b51c9a8adee690ff4"
)
_CATALOG_SHA256 = (
    "37e3d80d097fe03b19930e21a8390b46c2726e8b658aa7df5f4ae20892e2e629"
)


class MemoryConcurrencyFacadeTests(unittest.TestCase):
    def test_facade_reexports_canonical_types_catalog_and_entry_points(self) -> None:
        canonical_types = {
            "CapabilityKind": memory_concurrency_types.CapabilityKind,
            "ConcurrencyModelStrength": (
                memory_concurrency_types.ConcurrencyModelStrength
            ),
            "SafetyModelStrength": memory_concurrency_types.SafetyModelStrength,
            "MemorySafetyChecklistItem": (
                memory_concurrency_types.MemorySafetyChecklistItem
            ),
            "MemorySafetyDomainDraft": (
                memory_concurrency_types.MemorySafetyDomainDraft
            ),
            "MemorySafetyEvaluation": (
                memory_concurrency_types.MemorySafetyEvaluation
            ),
            "MemoryConcurrencySafetyEvaluator": (
                memory_concurrency_evaluation.MemoryConcurrencySafetyEvaluator
            ),
        }
        for name, canonical_type in canonical_types.items():
            with self.subTest(name=name):
                self.assertIs(
                    getattr(memory_concurrency_safety, name), canonical_type
                )
        self.assertIs(
            memory_concurrency_safety.MEMORY_SAFETY_CHECKLIST,
            memory_concurrency_catalog.MEMORY_SAFETY_CHECKLIST,
        )
        self.assertIs(
            memory_concurrency_safety.evaluate_memory_concurrency_safety,
            memory_concurrency_evaluation.evaluate_memory_concurrency_safety,
        )

    def test_historical_public_imports_remain_available(self) -> None:
        expected = {
            "CapabilityBoundary",
            "CapabilityDomain",
            "CapabilityKind",
            "ClosedStrEnum",
            "ConcurrencyModelStrength",
            "Enum",
            "EvidenceBundle",
            "EvidenceKind",
            "EvidenceRecord",
            "EvidenceStatus",
            "GapCategory",
            "GapEntry",
            "GuardedEvidence",
            "Iterable",
            "MEMORY_SAFETY_CHECKLIST",
            "Mapping",
            "MemoryConcurrencySafetyEvaluator",
            "MemorySafetyChecklistItem",
            "MemorySafetyDomainDraft",
            "MemorySafetyEvaluation",
            "ReferenceId",
            "SafetyModelStrength",
            "Severity",
            "StableId",
            "TargetLevel",
            "dataclass",
            "evaluate_memory_concurrency_safety",
            "guard_evidence",
            "is_admitted_implementation",
            "reference",
            "stable_id",
        }
        self.assertLessEqual(expected, set(vars(memory_concurrency_safety)))

    def test_moved_types_keep_historical_pickle_identity(self) -> None:
        public_types = (
            memory_concurrency_safety.CapabilityKind,
            memory_concurrency_safety.ConcurrencyModelStrength,
            memory_concurrency_safety.SafetyModelStrength,
            memory_concurrency_safety.MemorySafetyChecklistItem,
            memory_concurrency_safety.MemorySafetyDomainDraft,
            memory_concurrency_safety.MemorySafetyEvaluation,
            memory_concurrency_safety.MemoryConcurrencySafetyEvaluator,
        )
        for public_type in public_types:
            with self.subTest(public_type=public_type.__name__):
                self.assertEqual(
                    public_type.__module__, memory_concurrency_safety.__name__
                )
        self.assertEqual(
            pickle.loads(pickle.dumps(public_types, protocol=4)), public_types
        )
        self.assertEqual(
            memory_concurrency_safety.evaluate_memory_concurrency_safety.__module__,
            memory_concurrency_safety.__name__,
        )

        result = memory_concurrency_safety.evaluate_memory_concurrency_safety(
            _EMPTY_BUNDLE
        )
        payload = pickle.dumps(result, protocol=4)
        self.assertNotIn(b"memory_concurrency_types", payload)
        self.assertNotIn(b"memory_concurrency_evaluation", payload)
        self.assertIs(
            type(pickle.loads(payload)),
            memory_concurrency_safety.MemorySafetyEvaluation,
        )
        restored = pickle.loads(payload)
        self.assertEqual(restored, result)
        self.assertEqual(hash(restored), hash(result))
        catalog = memory_concurrency_safety.MEMORY_SAFETY_CHECKLIST
        restored_catalog = pickle.loads(pickle.dumps(catalog, protocol=4))
        self.assertEqual(
            restored_catalog,
            catalog,
        )
        self.assertEqual(hash(restored_catalog), hash(catalog))

    def test_stable_json_matches_pre_split_contract(self) -> None:
        result = memory_concurrency_safety.evaluate_memory_concurrency_safety(
            _EMPTY_BUNDLE
        )
        result_hash = hashlib.sha256(
            stable_json_dumps(result).encode("utf-8")
        ).hexdigest()
        catalog_hash = hashlib.sha256(
            stable_json_dumps(
                memory_concurrency_safety.MEMORY_SAFETY_CHECKLIST
            ).encode("utf-8")
        ).hexdigest()
        self.assertEqual(result_hash, _EMPTY_EVALUATION_SHA256)
        self.assertEqual(catalog_hash, _CATALOG_SHA256)


if __name__ == "__main__":
    unittest.main()
