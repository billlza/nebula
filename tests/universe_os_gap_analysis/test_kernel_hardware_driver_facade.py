"""Compatibility contracts for the kernel/hardware/driver facade split."""

from __future__ import annotations

import pickle
import unittest

from tools.universe_os_gap_analysis.evaluators import (
    kernel_hardware_driver as facade,
)
from tools.universe_os_gap_analysis.evaluators.kernel_hardware_driver_catalog import (
    KERNEL_HARDWARE_DRIVER_CHECKLIST as INTERNAL_CHECKLIST,
)
from tools.universe_os_gap_analysis.evaluators.kernel_hardware_driver_evaluation import (
    KernelHardwareDriverEvaluator as InternalEvaluator,
    evaluate_kernel_hardware_driver as internal_evaluate,
)
from tools.universe_os_gap_analysis.evaluators.kernel_hardware_driver_types import (
    CapabilityAspect as InternalCapabilityAspect,
    KernelHardwareDriverEvaluation as InternalEvaluation,
    SubsystemChecklistItem as InternalChecklistItem,
    SubsystemDomainDraft as InternalDomainDraft,
)

_PUBLIC_MODULE = (
    "tools.universe_os_gap_analysis.evaluators.kernel_hardware_driver"
)
_EXPECTED_PUBLIC_NAMES = (
    "ASPECT_DRIVER",
    "ASPECT_HARDWARE",
    "ASPECT_KERNEL",
    "CapabilityAspect",
    "CapabilityDomain",
    "Enum",
    "EvidenceBundle",
    "EvidenceKind",
    "EvidenceRecord",
    "EvidenceStatus",
    "GapCategory",
    "GapEntry",
    "GuardedEvidence",
    "Iterable",
    "KERNEL_HARDWARE_DRIVER_CHECKLIST",
    "KernelHardwareDriverEvaluation",
    "KernelHardwareDriverEvaluator",
    "Mapping",
    "MaturityScore",
    "ReferenceId",
    "Severity",
    "StableId",
    "SubsystemChecklistItem",
    "SubsystemDomainDraft",
    "TargetLevel",
    "annotations",
    "dataclass",
    "evaluate_kernel_hardware_driver",
    "guard_evidence",
    "is_admitted_implementation",
    "reference",
    "stable_id",
)


class FacadeCompatibilityTests(unittest.TestCase):
    def test_original_public_namespace_is_preserved(self) -> None:
        public_names = tuple(
            name for name in dir(facade) if not name.startswith("_")
        )
        self.assertEqual(public_names, _EXPECTED_PUBLIC_NAMES)

    def test_facade_reexports_internal_objects_without_wrapper_types(self) -> None:
        self.assertIs(facade.CapabilityAspect, InternalCapabilityAspect)
        self.assertIs(facade.SubsystemChecklistItem, InternalChecklistItem)
        self.assertIs(facade.SubsystemDomainDraft, InternalDomainDraft)
        self.assertIs(facade.KernelHardwareDriverEvaluation, InternalEvaluation)
        self.assertIs(facade.KernelHardwareDriverEvaluator, InternalEvaluator)
        self.assertIs(facade.evaluate_kernel_hardware_driver, internal_evaluate)
        self.assertIs(
            facade.KERNEL_HARDWARE_DRIVER_CHECKLIST,
            INTERNAL_CHECKLIST,
        )

    def test_qualified_names_keep_the_original_pickle_surface(self) -> None:
        symbols = (
            facade.CapabilityAspect,
            facade.SubsystemChecklistItem,
            facade.SubsystemDomainDraft,
            facade.KernelHardwareDriverEvaluation,
            facade.KernelHardwareDriverEvaluator,
            facade.evaluate_kernel_hardware_driver,
        )
        for symbol in symbols:
            self.assertEqual(symbol.__module__, _PUBLIC_MODULE)

        serialized = pickle.dumps(symbols, protocol=5)
        self.assertNotIn(b"kernel_hardware_driver_types", serialized)
        self.assertNotIn(b"kernel_hardware_driver_evaluation", serialized)
        self.assertEqual(pickle.loads(serialized), symbols)

    def test_evaluation_value_round_trips_through_pickle(self) -> None:
        bundle = facade.EvidenceBundle(records=(), by_claim_key={})
        result = facade.evaluate_kernel_hardware_driver(bundle)
        self.assertEqual(
            pickle.loads(pickle.dumps(result, protocol=5)),
            result,
        )


if __name__ == "__main__":
    unittest.main()
