"""Fail-closed current-evidence admission tests."""

from __future__ import annotations

import dataclasses
import unittest

from tools.universe_os_gap_analysis.current_evidence import (
    CurrentEvidenceResolver,
    is_admitted_implementation,
    record_may_describe_capability,
)
from tools.universe_os_gap_analysis.gate_registry_schema import (
    CurrentDirectEvidenceBinding,
)
from tools.universe_os_gap_analysis.identifiers import reference
from tools.universe_os_gap_analysis.models import (
    ConfidenceRating,
    EvidenceKind,
    EvidenceRecord,
    EvidenceScope,
    EvidenceStatus,
    ExecutionState,
    LocationKind,
    RevisionOrigin,
    SourceCategory,
    SourceLocation,
    TargetLevel,
    VerificationState,
)


_CAPABILITY = "capability-fixture"
_TARGET = TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM
_PATH = "frontend/parser.cpp"
_GATE = "UOS-BE-001"


def _binding() -> CurrentDirectEvidenceBinding:
    return CurrentDirectEvidenceBinding(
        evidence_kind=EvidenceKind.SOURCE,
        subject_id=_PATH,
        status=EvidenceStatus.EXPERIMENTAL,
        capability_ids=(_CAPABILITY,),
        target_levels=(_TARGET,),
        gate_ids=(_GATE,),
        relationship="Narrow frontend evidence only.",
    )


def _record(**changes: object) -> EvidenceRecord:
    base = EvidenceRecord(
        id="evidence-current-fixture",
        claim_key=f"source:{_PATH}",
        claim="Current parser frontend implementation.",
        status=EvidenceStatus.EXPERIMENTAL,
        source_path=_PATH,
        location=SourceLocation(kind=LocationKind.SYMBOL, value="Parser"),
        revision_ref=reference("revision-current-fixture"),
        origin=RevisionOrigin.CURRENT_WORKTREE,
        evidence_kind=EvidenceKind.SOURCE,
        confidence=ConfidenceRating.MEDIUM,
        scope=EvidenceScope(
            capability_ids=(reference(_CAPABILITY),),
            target_levels=(_TARGET,),
        ),
        limitations=("Narrow frontend evidence only.",),
        trust_assumptions=(),
        verification_state=VerificationState.VALIDATED,
    )
    return dataclasses.replace(base, **changes)


class CurrentEvidenceAdmissionTests(unittest.TestCase):
    def test_programmatic_artifact_binding_is_rejected(self) -> None:
        artifact_binding = dataclasses.replace(
            _binding(),
            evidence_kind=EvidenceKind.ARTIFACT,
            subject_id="NativeArtifactMetadata:compiler.out.nebmeta",
        )

        with self.assertRaisesRegex(ValueError, "Source or TestExecution"):
            CurrentEvidenceResolver((artifact_binding,))

    def test_exact_validated_record_is_admitted(self) -> None:
        record = _record()
        self.assertTrue(is_admitted_implementation(record, _CAPABILITY, _TARGET))
        self.assertEqual(
            CurrentEvidenceResolver((_binding(),)).records_for_gate(_GATE, (record,)),
            (record,),
        )

    def test_not_run_failed_and_wrong_scope_never_receive_credit(self) -> None:
        cases = (
            _record(verification_state=VerificationState.NOT_RUN),
            _record(verification_state=VerificationState.FAILED),
            _record(
                scope=EvidenceScope(
                    capability_ids=(reference("capability-other"),),
                    target_levels=(_TARGET,),
                )
            ),
            _record(
                scope=EvidenceScope(
                    capability_ids=(reference(_CAPABILITY),),
                    target_levels=(TargetLevel.T5_OPERABLE_UNIVERSE_OS,),
                )
            ),
        )
        resolver = CurrentEvidenceResolver((_binding(),))
        for record in cases:
            with self.subTest(record=record):
                self.assertFalse(
                    is_admitted_implementation(record, _CAPABILITY, _TARGET)
                )
                self.assertEqual(resolver.records_for_gate(_GATE, (record,)), ())

    def test_unvalidated_evidence_remains_descriptive_but_wrong_scope_credit_does_not(self) -> None:
        not_run = _record(verification_state=VerificationState.NOT_RUN)
        wrong_scope = _record(
            scope=EvidenceScope(
                capability_ids=(reference("capability-other"),),
                target_levels=(_TARGET,),
            )
        )
        self.assertTrue(
            record_may_describe_capability(not_run, _CAPABILITY, _TARGET)
        )
        self.assertFalse(
            record_may_describe_capability(wrong_scope, _CAPABILITY, _TARGET)
        )

    def test_admission_preserves_registry_relationship(self) -> None:
        admission = CurrentEvidenceResolver((_binding(),)).for_source(
            _PATH,
            category=SourceCategory.SOURCE_CODE,
            origin=RevisionOrigin.CURRENT_WORKTREE,
            inspected=True,
            execution_state=ExecutionState.VALIDATED,
        )
        assert admission is not None
        self.assertEqual(admission.relationship, "Narrow frontend evidence only.")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
