"""Unknown, preview, and scoped-evidence cases for the curated baseline.

Loaded by :mod:`test_baseline_integration` so these closely related boundary
contracts stay visible in direct and discovery-based runs without one oversized
integration-test module.
"""

from __future__ import annotations

import unittest

from tools.universe_os_gap_analysis.models import EvidenceKind, EvidenceStatus

from .test_baseline_integration import (
    _GA_STATUSES,
    _HOSTED_LEVELS,
    _PREVIEW_STATUSES,
    _REPO_LOCAL_CAP,
    _SUBSTRATE_LEVELS,
    _curated,
)


class UnknownBoundaryTests(unittest.TestCase):
    """Pathless or unresolved evidence stays bounded as ``Unknown``."""

    def setUp(self) -> None:
        self.context, self.model = _curated()

    def test_unknown_status_is_represented(self) -> None:
        unknown_records = [
            record
            for record in self.model.evidence_records
            if record.status is EvidenceStatus.UNKNOWN
        ]
        self.assertTrue(
            unknown_records, "expected pathless/unresolved Unknown evidence"
        )

    def test_unknown_is_never_upgraded_to_ga(self) -> None:
        for record in self.model.evidence_records:
            if record.status is EvidenceStatus.UNKNOWN:
                self.assertNotIn(record.status, _GA_STATUSES)
        for assessment in self.model.assessments:
            if assessment.evidence_status is EvidenceStatus.UNKNOWN:
                self.assertNotIn(assessment.evidence_status, _GA_STATUSES)

    def test_unknown_summaries_remain_zero_and_uncredited(self) -> None:
        checked = 0
        for assessment in self.model.assessments:
            if assessment.evidence_status is EvidenceStatus.UNKNOWN:
                checked += 1
                self.assertEqual(int(assessment.raw_score), 0)
                self.assertEqual(int(assessment.effective_score), 0)
                self.assertEqual(assessment.evidence_ids, ())
        self.assertGreater(checked, 0, "expected Unknown domain summaries")

    def test_unknown_assessments_capped_at_repository_local_two(self) -> None:
        for assessment in self.model.assessments:
            if assessment.evidence_status is EvidenceStatus.UNKNOWN:
                self.assertLessEqual(
                    int(assessment.effective_score), _REPO_LOCAL_CAP
                )
                self.assertLessEqual(int(assessment.raw_score), _REPO_LOCAL_CAP)


class PreviewBoundaryTests(unittest.TestCase):
    """Installed/repository preview never upgrades or reaches the substrate."""

    def setUp(self) -> None:
        self.context, self.model = _curated()
        self.domain_by_id = {str(domain.id): domain for domain in self.model.domains}

    def test_preview_and_ga_statuses_are_disjoint(self) -> None:
        self.assertEqual(_PREVIEW_STATUSES & _GA_STATUSES, frozenset())

    def test_preview_records_are_never_upgraded_to_ga(self) -> None:
        for record in self.model.evidence_records:
            if record.status in _PREVIEW_STATUSES:
                self.assertNotIn(record.status, _GA_STATUSES)

    def test_preview_summaries_never_sit_on_the_substrate(self) -> None:
        for assessment in self.model.assessments:
            if assessment.evidence_status in _PREVIEW_STATUSES:
                domain = self.domain_by_id[str(assessment.domain_id)]
                self.assertIn(domain.target_level, _HOSTED_LEVELS)
                self.assertNotIn(domain.target_level, _SUBSTRATE_LEVELS)

    def test_preview_gates_never_sit_on_the_substrate(self) -> None:
        for gate in self.model.hard_gates:
            if gate.status in _PREVIEW_STATUSES:
                self.assertIn(gate.target_level, _HOSTED_LEVELS)
                self.assertNotIn(gate.target_level, _SUBSTRATE_LEVELS)

    def test_no_substrate_gate_or_summary_carries_a_preview_status(self) -> None:
        for gate in self.model.hard_gates:
            if gate.target_level in _SUBSTRATE_LEVELS:
                self.assertNotIn(gate.status, _PREVIEW_STATUSES)
        for assessment in self.model.assessments:
            domain = self.domain_by_id[str(assessment.domain_id)]
            if domain.target_level in _SUBSTRATE_LEVELS:
                self.assertNotIn(assessment.evidence_status, _PREVIEW_STATUSES)


class ScopedReleaseIsolationTests(unittest.TestCase):
    """Scoped hosted and release evidence cannot lift substrate maturity."""

    def setUp(self) -> None:
        self.context, self.model = _curated()
        self.claim_by_id = {
            str(claim.evidence_id): claim for claim in self.context.guarded.claims
        }
        self.domain_by_id = {str(domain.id): domain for domain in self.model.domains}

    def test_some_evidence_is_flagged_scoped_from_substrate(self) -> None:
        blocked = [
            claim
            for claim in self.context.guarded.claims
            if claim.substrate_promotion_blocked
        ]
        self.assertTrue(blocked, "expected scoped evidence blocked from substrate")

    def test_hosted_examples_cannot_propagate_into_substrate(self) -> None:
        examples = [
            record
            for record in self.model.evidence_records
            if record.evidence_kind is EvidenceKind.EXAMPLE
        ]
        self.assertTrue(examples, "expected hosted example evidence")
        for record in examples:
            claim = self.claim_by_id.get(str(record.id))
            self.assertIsNotNone(claim)
            self.assertTrue(
                claim.substrate_promotion_blocked,
                msg=f"example {record.id} could leak into substrate maturity",
            )

    def test_scoped_evidence_does_not_lift_substrate_domains(self) -> None:
        for assessment in self.model.assessments:
            domain = self.domain_by_id[str(assessment.domain_id)]
            if domain.target_level in _SUBSTRATE_LEVELS:
                self.assertEqual(int(assessment.effective_score), 0)
