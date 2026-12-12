"""Evidence-qualification tests for non-zero assessments and Hard-Gates."""

from __future__ import annotations

import dataclasses
import unittest

from tests.universe_os_gap_analysis import test_validator as fixtures
from tools.universe_os_gap_analysis.identifiers import StableId
from tools.universe_os_gap_analysis.models import (
    AssessmentModel,
    EvidenceKind,
    EvidenceRecord,
    EvidenceScope,
    EvidenceStatus,
    TargetLevel,
    VerificationState,
)
from tools.universe_os_gap_analysis.validator import (
    EVD_INVALID_ASSESSMENT_SUPPORT,
    EVD_INVALID_GATE_SUPPORT,
    EVD_UNKNOWN_REFERENCE,
    validate_assessment_model,
)


def _replace_hosted_record(
    model: AssessmentModel, record: EvidenceRecord
) -> AssessmentModel:
    records = tuple(
        record if str(item.id) == "ev-hosted" else item
        for item in model.evidence_records
    )
    return dataclasses.replace(model, evidence_records=records)


class NonzeroAssessmentEvidenceTests(unittest.TestCase):
    def _assert_rejected(self, record: EvidenceRecord) -> None:
        model = fixtures.build_valid_model()
        result = validate_assessment_model(_replace_hosted_record(model, record))
        self.assertFalse(result.valid)
        self.assertIn(EVD_INVALID_ASSESSMENT_SUPPORT, fixtures._codes(result))

    def test_rejects_non_direct_evidence_kind(self) -> None:
        model = fixtures.build_valid_model()
        record = dataclasses.replace(
            model.evidence_records[0], evidence_kind=EvidenceKind.TEST_DEFINITION
        )
        self._assert_rejected(record)

    def test_rejects_non_implementation_statuses(self) -> None:
        model = fixtures.build_valid_model()
        for status in (
            EvidenceStatus.UNKNOWN,
            EvidenceStatus.PLANNED,
            EvidenceStatus.UNSUPPORTED,
        ):
            with self.subTest(status=status.value):
                self._assert_rejected(
                    dataclasses.replace(model.evidence_records[0], status=status)
                )

    def test_rejects_unvalidated_execution_states(self) -> None:
        model = fixtures.build_valid_model()
        for state in (
            VerificationState.NOT_RUN,
            VerificationState.UNAVAILABLE,
            VerificationState.FAILED,
        ):
            with self.subTest(state=state.value):
                self._assert_rejected(
                    dataclasses.replace(
                        model.evidence_records[0], verification_state=state
                    )
                )

    def test_rejects_wrong_or_empty_capability_scope(self) -> None:
        model = fixtures.build_valid_model()
        for scope in (
            EvidenceScope(),
            EvidenceScope(
                capability_ids=("domain-kernel",),
                target_levels=(TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,),
            ),
        ):
            with self.subTest(scope=scope):
                self._assert_rejected(
                    dataclasses.replace(model.evidence_records[0], scope=scope)
                )

    def test_rejects_wrong_target_scope(self) -> None:
        model = fixtures.build_valid_model()
        record = dataclasses.replace(
            model.evidence_records[0],
            scope=EvidenceScope(
                capability_ids=("domain-hosted",),
                target_levels=(TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,),
            ),
        )
        self._assert_rejected(record)

    def test_rejects_non_implementation_assessment_status(self) -> None:
        model = fixtures.build_valid_model()
        assessment = dataclasses.replace(
            model.assessments[0], evidence_status=EvidenceStatus.PLANNED
        )
        result = validate_assessment_model(
            dataclasses.replace(
                model, assessments=(assessment, model.assessments[1])
            )
        )
        self.assertFalse(result.valid)
        self.assertIn(EVD_INVALID_ASSESSMENT_SUPPORT, fixtures._codes(result))

    def test_rejects_empty_evidence(self) -> None:
        model = fixtures.build_valid_model()
        assessment = dataclasses.replace(model.assessments[0], evidence_ids=())
        result = validate_assessment_model(
            dataclasses.replace(
                model, assessments=(assessment, model.assessments[1])
            )
        )
        self.assertFalse(result.valid)
        self.assertIn(EVD_INVALID_ASSESSMENT_SUPPORT, fixtures._codes(result))

    def test_every_referenced_record_must_qualify(self) -> None:
        model = fixtures.build_valid_model()
        bad = dataclasses.replace(
            model.evidence_records[0],
            id=StableId("ev-bad"),
            claim_key="ev-bad",
            evidence_kind=EvidenceKind.TEST_DEFINITION,
        )
        assessment = dataclasses.replace(
            model.assessments[0], evidence_ids=("ev-hosted", "ev-bad")
        )
        result = validate_assessment_model(
            dataclasses.replace(
                model,
                evidence_records=(*model.evidence_records, bad),
                assessments=(assessment, model.assessments[1]),
            )
        )
        self.assertFalse(result.valid)
        self.assertIn(EVD_INVALID_ASSESSMENT_SUPPORT, fixtures._codes(result))


class NonzeroHardGateEvidenceTests(unittest.TestCase):
    def _assert_rejected(self, record: EvidenceRecord) -> None:
        model = fixtures.build_valid_model()
        result = validate_assessment_model(_replace_hosted_record(model, record))
        self.assertFalse(result.valid)
        self.assertIn(EVD_INVALID_GATE_SUPPORT, fixtures._codes(result))

    def test_rejects_empty_evidence(self) -> None:
        model = fixtures.build_valid_model()
        gate = dataclasses.replace(model.hard_gates[0], evidence_ids=())
        result = validate_assessment_model(
            dataclasses.replace(model, hard_gates=(gate, model.hard_gates[1]))
        )
        self.assertFalse(result.valid)
        self.assertIn(EVD_INVALID_GATE_SUPPORT, fixtures._codes(result))

    def test_allows_contextual_record_alongside_qualified_support(self) -> None:
        model = fixtures.build_valid_model()
        contextual = dataclasses.replace(
            model.evidence_records[0],
            id=StableId("ev-context"),
            claim_key="ev-context",
            evidence_kind=EvidenceKind.TEST_DEFINITION,
            status=EvidenceStatus.PLANNED,
            verification_state=VerificationState.NOT_RUN,
        )
        gate = dataclasses.replace(
            model.hard_gates[0], evidence_ids=("ev-context", "ev-hosted")
        )
        result = validate_assessment_model(
            dataclasses.replace(
                model,
                evidence_records=(*model.evidence_records, contextual),
                hard_gates=(gate, model.hard_gates[1]),
            )
        )
        self.assertTrue(result.valid, msg=result.findings)

    def test_rejects_unresolved_contextual_reference(self) -> None:
        model = fixtures.build_valid_model()
        gate = dataclasses.replace(
            model.hard_gates[0], evidence_ids=("ev-ghost", "ev-hosted")
        )
        result = validate_assessment_model(
            dataclasses.replace(model, hard_gates=(gate, model.hard_gates[1]))
        )
        self.assertFalse(result.valid)
        self.assertIn(EVD_UNKNOWN_REFERENCE, fixtures._codes(result))

    def test_rejects_non_direct_unimplemented_or_unvalidated_evidence(self) -> None:
        model = fixtures.build_valid_model()
        variants = (
            dataclasses.replace(
                model.evidence_records[0],
                evidence_kind=EvidenceKind.TEST_DEFINITION,
            ),
            *(
                dataclasses.replace(model.evidence_records[0], status=status)
                for status in (
                    EvidenceStatus.UNKNOWN,
                    EvidenceStatus.PLANNED,
                    EvidenceStatus.UNSUPPORTED,
                )
            ),
            dataclasses.replace(
                model.evidence_records[0],
                verification_state=VerificationState.NOT_RUN,
            ),
            dataclasses.replace(
                model.evidence_records[0],
                verification_state=VerificationState.FAILED,
            ),
        )
        for record in variants:
            with self.subTest(record=record):
                self._assert_rejected(record)

    def test_rejects_wrong_capability_or_target_scope(self) -> None:
        model = fixtures.build_valid_model()
        scopes = (
            EvidenceScope(),
            EvidenceScope(
                capability_ids=("domain-kernel",),
                target_levels=(TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,),
            ),
            EvidenceScope(
                capability_ids=("domain-hosted",),
                target_levels=(TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,),
            ),
        )
        for scope in scopes:
            with self.subTest(scope=scope):
                self._assert_rejected(
                    dataclasses.replace(model.evidence_records[0], scope=scope)
                )

    def test_rejects_non_implementation_gate_status(self) -> None:
        model = fixtures.build_valid_model()
        gate = dataclasses.replace(
            model.hard_gates[0], status=EvidenceStatus.UNSUPPORTED
        )
        result = validate_assessment_model(
            dataclasses.replace(model, hard_gates=(gate, model.hard_gates[1]))
        )
        self.assertFalse(result.valid)
        self.assertIn(EVD_INVALID_GATE_SUPPORT, fixtures._codes(result))


if __name__ == "__main__":
    unittest.main()
