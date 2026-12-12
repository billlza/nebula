"""Scope-admission regressions for the shared declarative evaluator."""

from __future__ import annotations

import unittest

from tools.universe_os_gap_analysis.language_evaluator import (
    LANGUAGE_TYPE_SYSTEM_CHECKLIST,
    evaluate_language_type_system,
)
from tools.universe_os_gap_analysis.models import (
    EvidenceKind,
    TargetLevel,
    VerificationState,
)

from .test_language_evaluator import _bundle, _record


class DeclarativeEvaluatorScopeTests(unittest.TestCase):
    def test_wrong_scope_or_unvalidated_parser_is_context_only(self) -> None:
        records = [
            _record(
                claim_key="source:spec/language_core.md",
                source_path="spec/language_core.md",
            ),
            _record(
                claim_key="source:frontend/parser.cpp",
                source_path="frontend/parser.cpp",
                evidence_kind=EvidenceKind.SOURCE,
                capability_id="capability-unrelated",
                target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
            ),
            _record(
                claim_key="source:frontend/typecheck.cpp",
                source_path="frontend/typecheck.cpp",
                evidence_kind=EvidenceKind.SOURCE,
                capability_id=str(LANGUAGE_TYPE_SYSTEM_CHECKLIST.domain_id),
                target_level=LANGUAGE_TYPE_SYSTEM_CHECKLIST.target_level,
                verification_state=VerificationState.NOT_RUN,
            ),
        ]
        draft = evaluate_language_type_system(_bundle(records))
        finding = draft.finding_for("control-flow")
        assert finding is not None
        self.assertFalse(finding.has_parser_typechecker)
        self.assertEqual(len(finding.contextual_evidence_ids), 2)
        self.assertTrue(
            set(finding.contextual_evidence_ids).issubset(draft.domain.evidence_ids)
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
