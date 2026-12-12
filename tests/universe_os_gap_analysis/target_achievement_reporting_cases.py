"""Reporting, production-blocker, and fail-closed target-achievement cases.

Loaded by ``test_target_achievement.load_tests`` so both direct module runs and
normal discovery retain the historical suite without one oversized test file.
"""

from __future__ import annotations

import unittest

from tools.universe_os_gap_analysis.hard_gate_graph import build_hard_gate_graph
from tools.universe_os_gap_analysis.maturity import assess_domains
from tools.universe_os_gap_analysis.models import MaturityScore, TargetLevel
from tools.universe_os_gap_analysis.target_achievement import (
    NON_AGGREGATE_STATEMENT,
    TGT_DUPLICATE_REQUIREMENT,
    TGT_UNKNOWN_DOMAIN,
    MandatoryDomainRequirement,
    TargetAchievementError,
    evaluate_target_achievement,
    production_backend_blocker,
)

from .test_target_achievement import _did, _domain_input, _gate, _gid


class ProductionBackendBlockerTests(unittest.TestCase):
    """A generated-C++/host-tooling blocker keeps T1 unachieved."""

    def _all_satisfied_t1(self):
        gate = _gate(
            "t1",
            level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
            score=MaturityScore.SUPPORTED_PRODUCTION_CAPABILITY,
        )
        graph = build_hard_gate_graph((gate,))
        assessment = assess_domains((_domain_input("d1", "t1", 4),), graph)
        requirements = (
            MandatoryDomainRequirement(
                domain_id=_did("d1"),
                target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
                minimum_maturity=MaturityScore.SUPPORTED_PRODUCTION_CAPABILITY,
            ),
        )
        return assessment, graph, requirements

    def test_active_blocker_keeps_t1_unachieved(self) -> None:
        assessment, graph, requirements = self._all_satisfied_t1()
        report = evaluate_target_achievement(
            assessment=assessment,
            graph=graph,
            mandatory_requirements=requirements,
            gate_threshold=MaturityScore.SUPPORTED_PRODUCTION_CAPABILITY,
            scoped_blockers=(production_backend_blocker(),),
        )
        result = report.result_for(TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM)
        self.assertEqual(result.unmet_mandatory_domains, ())
        self.assertEqual(result.unsatisfied_gate_ids, ())
        self.assertFalse(result.achieved)
        self.assertEqual(len(result.active_blockers), 1)
        self.assertEqual(result.active_blockers[0].requirement_refs, ("7.4", "7.5", "15.2"))
        self.assertTrue(any("7.4" in limitation for limitation in result.limitations))

    def test_blocker_is_scoped_to_t1_only(self) -> None:
        assessment, graph, requirements = self._all_satisfied_t1()
        report = evaluate_target_achievement(
            assessment=assessment,
            graph=graph,
            mandatory_requirements=requirements,
            gate_threshold=MaturityScore.SUPPORTED_PRODUCTION_CAPABILITY,
            scoped_blockers=(production_backend_blocker(),),
        )
        for result in report.results:
            expected_count = (
                1 if result.level is TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM else 0
            )
            self.assertEqual(len(result.active_blockers), expected_count)

    def test_inactive_blocker_does_not_block(self) -> None:
        assessment, graph, requirements = self._all_satisfied_t1()
        report = evaluate_target_achievement(
            assessment=assessment,
            graph=graph,
            mandatory_requirements=requirements,
            gate_threshold=MaturityScore.SUPPORTED_PRODUCTION_CAPABILITY,
            scoped_blockers=(production_backend_blocker(active=False),),
        )
        result = report.result_for(TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM)
        self.assertTrue(result.achieved)
        self.assertEqual(result.active_blockers, ())


class ReportingAndOrdinalTests(unittest.TestCase):
    """Reports blockers and next gates without inventing aggregate scores."""

    def test_reports_next_gate_and_blocking_dependencies(self) -> None:
        gates = (
            _gate(
                "t1",
                level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
                score=MaturityScore.ABSENT,
            ),
            _gate(
                "t2",
                level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
                dependencies=("t1",),
                score=MaturityScore.ABSENT,
            ),
        )
        graph = build_hard_gate_graph(gates)
        assessment = assess_domains((_domain_input("d_t2", "t2", 0),), graph)
        requirements = (
            MandatoryDomainRequirement(
                domain_id=_did("d_t2"),
                target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
                minimum_maturity=MaturityScore.CROSS_HOST_CANDIDATE_CONTRACT,
            ),
        )
        report = evaluate_target_achievement(
            assessment=assessment,
            graph=graph,
            mandatory_requirements=requirements,
            gate_threshold=MaturityScore.CROSS_HOST_CANDIDATE_CONTRACT,
        )
        result = report.result_for(TargetLevel.T2_FREESTANDING_SUBSTRATE)
        self.assertFalse(result.achieved)
        self.assertIn(_gid("t1"), (str(gate_id) for gate_id in result.blocking_dependency_ids))
        self.assertEqual(str(result.next_hard_gate_id), _gid("t1"))

    def test_no_total_score_average_percentage_or_schedule(self) -> None:
        gate = _gate(
            "t1",
            level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
            score=MaturityScore.CROSS_HOST_CANDIDATE_CONTRACT,
        )
        graph = build_hard_gate_graph((gate,))
        assessment = assess_domains((_domain_input("d1", "t1", 3),), graph)
        report = evaluate_target_achievement(
            assessment=assessment,
            graph=graph,
            mandatory_requirements=(
                MandatoryDomainRequirement(
                    domain_id=_did("d1"),
                    target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
                    minimum_maturity=MaturityScore.CROSS_HOST_CANDIDATE_CONTRACT,
                ),
            ),
            gate_threshold=MaturityScore.CROSS_HOST_CANDIDATE_CONTRACT,
        )
        result = report.result_for(TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM)
        forbidden = {
            "total",
            "score",
            "average",
            "percent",
            "percentage",
            "schedule",
            "duration",
        }
        for name in forbidden:
            self.assertFalse(hasattr(result, name), f"unexpected aggregate field {name!r}")
        self.assertIsInstance(result.achieved, bool)
        self.assertIn(NON_AGGREGATE_STATEMENT, result.rationale)
        remainder = result.rationale.replace(NON_AGGREGATE_STATEMENT, "").lower()
        for word in ("%", "average", "schedule", "percent"):
            self.assertNotIn(word, remainder)

    def test_helper_accessors(self) -> None:
        gate = _gate(
            "t1",
            level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
            score=MaturityScore.CROSS_HOST_CANDIDATE_CONTRACT,
        )
        graph = build_hard_gate_graph((gate,))
        assessment = assess_domains((_domain_input("d1", "t1", 3),), graph)
        report = evaluate_target_achievement(
            assessment=assessment,
            graph=graph,
            mandatory_requirements=(
                MandatoryDomainRequirement(
                    domain_id=_did("d1"),
                    target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
                    minimum_maturity=MaturityScore.CROSS_HOST_CANDIDATE_CONTRACT,
                ),
            ),
            gate_threshold=MaturityScore.CROSS_HOST_CANDIDATE_CONTRACT,
        )
        self.assertIn(TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM, report.achieved_levels())
        for level in TargetLevel:
            result = report.result_for(level)
            self.assertEqual(report.is_achieved(level), result.achieved)


class FailClosedTests(unittest.TestCase):
    def _graph_and_assessment(self):
        gate = _gate(
            "t1",
            level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
            score=MaturityScore.CROSS_HOST_CANDIDATE_CONTRACT,
        )
        graph = build_hard_gate_graph((gate,))
        assessment = assess_domains((_domain_input("d1", "t1", 3),), graph)
        return graph, assessment

    def test_unknown_domain_fails_closed(self) -> None:
        graph, assessment = self._graph_and_assessment()
        with self.assertRaises(TargetAchievementError) as context:
            evaluate_target_achievement(
                assessment=assessment,
                graph=graph,
                mandatory_requirements=(
                    MandatoryDomainRequirement(
                        domain_id=_did("missing"),
                        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
                    ),
                ),
            )
        self.assertEqual(context.exception.code, TGT_UNKNOWN_DOMAIN)

    def test_duplicate_requirement_fails_closed(self) -> None:
        graph, assessment = self._graph_and_assessment()
        duplicate = MandatoryDomainRequirement(
            domain_id=_did("d1"),
            target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        )
        with self.assertRaises(TargetAchievementError) as context:
            evaluate_target_achievement(
                assessment=assessment,
                graph=graph,
                mandatory_requirements=(duplicate, duplicate),
            )
        self.assertEqual(context.exception.code, TGT_DUPLICATE_REQUIREMENT)
