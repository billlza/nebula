"""Compatibility contracts for the split runtime/library/package evaluator."""

from __future__ import annotations

import hashlib
import pickle
import unittest

from tools.universe_os_gap_analysis.evaluators import (
    runtime_library_package as facade,
    runtime_library_package_catalog as catalog,
    runtime_library_package_evaluation as evaluation,
    runtime_library_package_types as value_types,
)
from tools.universe_os_gap_analysis.evidence import EvidenceBundle
from tools.universe_os_gap_analysis.serialization import stable_json_bytes


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.evaluators.runtime_library_package"
_EMPTY_BUNDLE = EvidenceBundle(records=(), by_claim_key={})


class RuntimeLibraryPackageFacadeTests(unittest.TestCase):
    def test_facade_reexports_canonical_objects_without_wrappers(self) -> None:
        canonical_types = {
            "LibraryLayer": value_types.LibraryLayer,
            "RuntimeAspect": value_types.RuntimeAspect,
            "StdAssessmentDimension": value_types.StdAssessmentDimension,
            "PackageFacet": value_types.PackageFacet,
            "CapabilityKind": value_types.CapabilityKind,
            "RuntimeLibraryChecklistItem": value_types.RuntimeLibraryChecklistItem,
            "RuntimeLibraryDomainDraft": value_types.RuntimeLibraryDomainDraft,
            "RuntimeLibraryEvaluation": value_types.RuntimeLibraryEvaluation,
            "RuntimeLibraryPackageEvaluator": evaluation.RuntimeLibraryPackageEvaluator,
        }
        for name, canonical_type in canonical_types.items():
            with self.subTest(name=name):
                self.assertIs(getattr(facade, name), canonical_type)

        self.assertIs(
            facade.RUNTIME_LIBRARY_PACKAGE_CHECKLIST,
            catalog.RUNTIME_LIBRARY_PACKAGE_CHECKLIST,
        )
        self.assertIs(
            facade.classify_core_system_import,
            evaluation.classify_core_system_import,
        )
        self.assertIs(
            facade.evaluate_runtime_library_package,
            evaluation.evaluate_runtime_library_package,
        )

    def test_historical_public_import_surface_remains_available(self) -> None:
        expected = {
            "CapabilityDomain",
            "CapabilityKind",
            "ClosedStrEnum",
            "Enum",
            "EvidenceBundle",
            "EvidenceRecord",
            "EvidenceStatus",
            "GapCategory",
            "GapEntry",
            "GuardedEvidence",
            "Iterable",
            "LibraryLayer",
            "Mapping",
            "PackageFacet",
            "RUNTIME_LIBRARY_PACKAGE_CHECKLIST",
            "ReferenceId",
            "RuntimeAspect",
            "RuntimeLibraryChecklistItem",
            "RuntimeLibraryDomainDraft",
            "RuntimeLibraryEvaluation",
            "RuntimeLibraryPackageEvaluator",
            "Severity",
            "StableId",
            "StdAssessmentDimension",
            "TargetLevel",
            "classify_core_system_import",
            "dataclass",
            "evaluate_runtime_library_package",
            "guard_evidence",
            "is_admitted_implementation",
            "reference",
            "stable_id",
        }
        self.assertLessEqual(expected, set(vars(facade)))

    def test_moved_objects_keep_historical_pickle_identity(self) -> None:
        symbols = (
            facade.LibraryLayer,
            facade.RuntimeAspect,
            facade.StdAssessmentDimension,
            facade.PackageFacet,
            facade.CapabilityKind,
            facade.RuntimeLibraryChecklistItem,
            facade.RuntimeLibraryDomainDraft,
            facade.RuntimeLibraryEvaluation,
            facade.RuntimeLibraryPackageEvaluator,
            facade.classify_core_system_import,
            facade.evaluate_runtime_library_package,
        )
        for symbol in symbols:
            with self.subTest(symbol=symbol.__name__):
                self.assertEqual(symbol.__module__, _PUBLIC_MODULE)

        payload = pickle.dumps(symbols, protocol=4)
        self.assertNotIn(b"runtime_library_package_types", payload)
        self.assertNotIn(b"runtime_library_package_evaluation", payload)
        self.assertEqual(pickle.loads(payload), symbols)

        result = facade.evaluate_runtime_library_package(_EMPTY_BUNDLE)
        self.assertIs(
            type(pickle.loads(pickle.dumps(result, protocol=5))),
            facade.RuntimeLibraryEvaluation,
        )
        self.assertEqual(
            pickle.loads(pickle.dumps(result, protocol=5)),
            result,
        )

    def test_stable_json_hashes_retain_the_pre_split_contract(self) -> None:
        result = facade.evaluate_runtime_library_package(_EMPTY_BUNDLE)
        checklist_digest = hashlib.sha256(
            stable_json_bytes(facade.RUNTIME_LIBRARY_PACKAGE_CHECKLIST)
        ).hexdigest()
        evaluation_digest = hashlib.sha256(stable_json_bytes(result)).hexdigest()
        self.assertEqual(
            checklist_digest,
            "e24f9e701b1fa62bf6d8656c49d9bd745056444749c26373b687ca16b98fb183",
        )
        self.assertEqual(
            evaluation_digest,
            "186e11e6c80af1a3151c1b43bb8d6a15ccb2ea420f2c49944f70122425563ba2",
        )


if __name__ == "__main__":
    unittest.main()
