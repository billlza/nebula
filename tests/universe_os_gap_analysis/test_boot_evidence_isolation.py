"""Keep object-generation records separate from boot proof in mixed bundles."""

import unittest

from tools.universe_os_gap_analysis.claim_guard import guard_evidence
from tools.universe_os_gap_analysis.evaluators.boot import (
    BOOT_CHAIN_SPECS,
    evaluate_boot,
)
from tools.universe_os_gap_analysis.models import EvidenceStatus, TargetLevel

from .test_boot_evaluator import _BOOT_STAGES, _PRIMITIVE_DOMAIN, _bundle, _record


class BootEvidenceIsolationTests(unittest.TestCase):
    def test_primitive_claims_cannot_supply_context_to_a_boot_stage(self) -> None:
        # Appearing in claim text or a claim key must not bind an object
        # proof to a second stage, even if that stage is also mentioned.
        for text in ("qemu", "linked ELF", "boot media", "relocation processing"):
            with self.subTest(marker=text):
                record = _record(
                    claim_key="source:qemu/object",
                    claim=f"Primitive freestanding emission for the experimental subset {text}",
                    capability_id=_PRIMITIVE_DOMAIN,
                    target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
                )
                bundle = _bundle(record)
                for guard in (None, guard_evidence(_bundle())):
                    result = evaluate_boot(bundle, guard)
                    primitive = result.assessment_for("primitive-et-rel-object")
                    assert primitive is not None
                    self.assertEqual(primitive.supporting_evidence_ids, (record.id,))
                    for key in _BOOT_STAGES:
                        stage = result.assessment_for(key)
                        assert stage is not None
                        self.assertEqual(stage.supporting_evidence_ids, (), key)
                        self.assertFalse(stage.satisfied)
                        self.assertEqual(stage.observed_status, EvidenceStatus.UNSUPPORTED)

    def test_explicit_primitive_designation_and_independent_execution(self) -> None:
        domain = str(next(s.domain_id for s in BOOT_CHAIN_SPECS if s.key == "qemu-execution"))
        marked = _record(
            claim_key="object:input",
            claim="Input for QEMU serial output",
            capability_id=domain,
            target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        )
        direct = _record(
            claim_key="run:execution",
            claim="QEMU serial output matched the expected result",
            capability_id=domain,
            target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        )
        for records in ((marked,), (direct, marked), (marked, direct)):
            with self.subTest(keys=[r.claim_key for r in records]):
                bundle = _bundle(*records)
                guard = guard_evidence(bundle, primitive_object_claim_keys=(marked.claim_key,))
                result = evaluate_boot(bundle, guard)
                stage = result.assessment_for("qemu-execution")
                assert stage is not None
                self.assertEqual(stage.satisfied, direct in records)
                expected = (direct.id,) if direct in records else ()
                self.assertEqual(stage.supporting_evidence_ids, expected)
