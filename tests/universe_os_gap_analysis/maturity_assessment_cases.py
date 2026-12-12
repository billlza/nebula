"""Assessment-shape and fail-closed cases loaded by ``test_maturity``."""

from __future__ import annotations

import unittest

from tools.universe_os_gap_analysis.hard_gate_graph import build_hard_gate_graph
from tools.universe_os_gap_analysis.maturity import (
    MAT_DUPLICATE_DOMAIN,
    MAT_UNKNOWN_GATE,
    DomainClass,
    DomainMaturityInput,
    MaturityAssessmentError,
    assess_domains,
)
from tools.universe_os_gap_analysis.models import (
    CapabilityAssessment,
    ConfidenceRating,
    EvidenceKind,
    EvidenceStatus,
    MaturityScore,
)

from .test_maturity import _did, _gate, _gid, _record


class AssessmentShapeTests(unittest.TestCase):
    def test_one_ordinal_assessment_per_domain_with_all_fields(self) -> None:
        graph = build_hard_gate_graph((_gate("g1"), _gate("g2")))
        inputs = (
            DomainMaturityInput(
                domain_id=_did("d1"),
                gate_id=_gid("g1"),
                direct_evidence=(_record("a", status=EvidenceStatus.EXPERIMENTAL),),
                confidence=ConfidenceRating.MEDIUM,
                evidence_status=EvidenceStatus.EXPERIMENTAL,
            ),
            DomainMaturityInput(domain_id=_did("d2"), gate_id=_gid("g2")),
        )
        assessment = assess_domains(inputs, graph)
        self.assertEqual(len(assessment.assessments), 2)
        for capability in assessment.assessments:
            self.assertIsInstance(capability, CapabilityAssessment)
            self.assertIn(int(capability.raw_score), range(0, 6))
            self.assertIn(int(capability.effective_score), range(0, 6))
            self.assertLessEqual(int(capability.effective_score), int(capability.raw_score))
            self.assertTrue(capability.rationale.strip())
            self.assertTrue(str(capability.next_hard_gate_id).strip())
        self.assertIn("non-additive", assessment.assessments[0].rationale.lower())

    def test_language_tooling_cap_recorded_in_limitations(self) -> None:
        graph = build_hard_gate_graph((_gate("g"),))
        domain_input = DomainMaturityInput(
            domain_id=_did("d"),
            gate_id=_gid("g"),
            domain_class=DomainClass.LANGUAGE_TOOLING,
            direct_evidence=(
                _record("s", kind=EvidenceKind.SOURCE, status=EvidenceStatus.REPO_PREVIEW),
            ),
        )
        result = assess_domains((domain_input,), graph).result_for(_did("d"))
        assert result is not None
        self.assertTrue(result.language_tooling_capped)
        self.assertEqual(
            result.effective_score,
            MaturityScore.REPEATABLE_REPOSITORY_IMPLEMENTATION,
        )
        self.assertTrue(any("15.4" in value for value in result.assessment.limitations))

    def test_next_hard_gate_defaults_to_domain_gate(self) -> None:
        graph = build_hard_gate_graph((_gate("g"),))
        domain_input = DomainMaturityInput(domain_id=_did("d"), gate_id=_gid("g"))
        result = assess_domains((domain_input,), graph).result_for(_did("d"))
        assert result is not None
        self.assertEqual(str(result.assessment.next_hard_gate_id), _gid("g"))


class FailClosedTests(unittest.TestCase):
    def test_unknown_gate_fails_closed(self) -> None:
        graph = build_hard_gate_graph((_gate("g"),))
        domain_input = DomainMaturityInput(
            domain_id=_did("d"), gate_id=_gid("missing")
        )
        with self.assertRaises(MaturityAssessmentError) as context:
            assess_domains((domain_input,), graph)
        self.assertEqual(context.exception.code, MAT_UNKNOWN_GATE)

    def test_duplicate_domain_fails_closed(self) -> None:
        graph = build_hard_gate_graph((_gate("g"),))
        duplicate = DomainMaturityInput(domain_id=_did("d"), gate_id=_gid("g"))
        with self.assertRaises(MaturityAssessmentError) as context:
            assess_domains((duplicate, duplicate), graph)
        self.assertEqual(context.exception.code, MAT_DUPLICATE_DOMAIN)
