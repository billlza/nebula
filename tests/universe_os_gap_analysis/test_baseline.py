"""Real-repository curated baseline tests (Task 14.2).

These tests drive the curated baseline assembler
(:func:`tools.universe_os_gap_analysis.baseline.build_curated_model`) against the
*real* Nebula repository through the deterministic pipeline. They assert the
evidence discipline the curated baseline must uphold:

* the curated model is valid (the single publish validator accepts it);
* every OS-substrate domain (``T2``-``T5``: freestanding runtime, linked/bootable
  chain, kernel, drivers, UniverseOS userspace) stays at maturity 0 / Unsupported
  with no credited evidence (Requirements 3.6, 10.6, 15.5);
* hosted-adjacency / language-platform domains reflect their evidenced maturity
  but never exceed repository-local 2 (Requirements 15.1, 15.4);
* no capability is inferred from plans (a domain whose only evidence is
  planned/specification text scores 0); and
* a real-repository ``run_pipeline`` reaches ``EXIT_OK`` and atomically publishes
  every artifact.
"""

from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.universe_os_gap_analysis.baseline import _anchor_evidence_id
from tools.universe_os_gap_analysis.baseline_evaluations import (
    DomainVerdict,
    EvaluationCollection,
    _dedupe_by_id,
)
from tools.universe_os_gap_analysis.hard_gate_graph import (
    GRF_UNKNOWN_NODE,
    build_hard_gate_graph,
)
from tools.universe_os_gap_analysis.identifiers import RepositoryPath
from tools.universe_os_gap_analysis.json_renderer import build_reference_graph
from tools.universe_os_gap_analysis.models import MaturityScore, TargetLevel
from tools.universe_os_gap_analysis.pipeline import (
    EXIT_OK,
    PipelineConfig,
    run_pipeline,
)
from tools.universe_os_gap_analysis.publication_ownership import OUTPUT_OWNER_MARKER
from tools.universe_os_gap_analysis.table_renderer import (
    check_table_parity,
    render_tables,
)
from tools.universe_os_gap_analysis.validator import validate_assessment_model

from .test_validator import build_valid_model

_SUBSTRATE_LEVELS = frozenset(
    {
        TargetLevel.T2_FREESTANDING_SUBSTRATE,
        TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM,
        TargetLevel.T5_OPERABLE_UNIVERSE_OS,
    }
)

_PUBLISHED_ARTIFACTS = frozenset(
    {
        "assessment.json",
        "assessment.md",
        "assessment.schema.json",
        "assessment.manifest.json",
        "capability_matrix.csv",
        "capability_matrix.json",
        "gap_register.csv",
        "gap_register.json",
    }
)


def _real_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _dry_run_model():
    """Assemble the curated model for the real repo via a dry-run pipeline."""

    with TemporaryDirectory() as tmp:
        config = PipelineConfig(
            repo_root=_real_repo_root(),
            output_dir=Path(tmp) / "assessment-output",
            dry_run=True,
        )
        result = run_pipeline(config)
    if result.exit_code != EXIT_OK or result.model is None:
        raise AssertionError(f"curated dry run failed ({result.error_code}): {result.findings}")
    return result


class GapDependencyBindingTests(unittest.TestCase):
    def setUp(self) -> None:
        model = build_valid_model()
        self.gap = model.gaps[0]
        self.domains = model.domains
        self.local = tuple(
            replace(domain, dependency_gate_ids=("local-group",))
            for domain in self.domains
        )

    def test_identical_gap_reuse_preserves_first_occurrence(self) -> None:
        second = replace(self.gap, id="gap.second")
        gaps = _dedupe_by_id((self.gap, second, replace(self.gap)))
        self.assertEqual(gaps, (self.gap, second))
        self.assertIs(gaps[0], self.gap)

    def test_conflicting_gap_definitions_cannot_discard_a_verdict(self) -> None:
        changed = replace(self.gap, recommendation="Different owner recommendation")
        for pair in ((self.gap, changed), (changed, self.gap)):
            with self.subTest(first=pair[0].recommendation):
                with self.assertRaisesRegex(ValueError, "conflicting gap definitions") as error:
                    _dedupe_by_id(pair)
                self.assertIn(str(self.gap.id), str(error.exception))

    def _evaluations(self, domains):
        return EvaluationCollection(
            verdicts=tuple(
                DomainVerdict(
                    domain=domain,
                    observed_status=self.gap.current_status,
                    supporting_evidence_ids=(),
                    limitations=(),
                    satisfied=False,
                    score_cap=MaturityScore.ABSENT,
                )
                for domain in domains
            ),
            gaps=(self.gap,),
            evaluator_gates=(),
        )

    def test_shared_local_key_translates_by_domain_without_adding_dependencies(self) -> None:
        first, second = self.domains
        mapped = (
            replace(first, dependency_gate_ids=("gate-left", "gate-both")),
            replace(second, dependency_gate_ids=("gate-right", "gate-both")),
        )
        left = replace(self.gap, domain_ids=(first.id,), dependencies=("local-group",))
        right = replace(left, domain_ids=(second.id,))
        both = replace(left, domain_ids=(first.id, second.id))
        actual = self._evaluations(self.local).bind_gap_dependencies(
            (left, right, both, self.gap), mapped
        )
        self.assertEqual(actual[0], replace(left, dependencies=("gate-left", "gate-both")))
        self.assertEqual(actual[1], replace(right, dependencies=("gate-right", "gate-both")))
        self.assertEqual(actual[2].dependencies, ("gate-both", "gate-left", "gate-right"))
        self.assertEqual(actual[3], self.gap)
        self.assertEqual(left.dependencies, ("local-group",))

    def test_reject_unbound_partial_or_missing_gate_groups(self) -> None:
        owner = self.local[0]
        dep = replace(self.gap, domain_ids=(owner.id,), dependencies=("local-group",))
        multiple = replace(owner, dependency_gate_ids=("local-group", "also-required"))
        empty = replace(owner, dependency_gate_ids=())
        for local, gap, bound in (
            (owner, replace(dep, dependencies=("missing",)), self.domains),
            (multiple, dep, self.domains),
            (owner, dep, (empty,)),
            (owner, dep, ()),
        ):
            with self.subTest(gap=gap.id, owners=len(bound)), self.assertRaises(ValueError):
                self._evaluations((local,)).bind_gap_dependencies((gap,), bound)


class CuratedBaselineValidityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.result = _dry_run_model()
        cls.model = cls.result.model

    def test_curated_baseline_reaches_exit_ok(self) -> None:
        self.assertEqual(self.result.exit_code, EXIT_OK, msg=self.result.findings)
        self.assertIsNotNone(self.model)

    def test_curated_model_is_valid(self) -> None:
        result = validate_assessment_model(self.model)
        self.assertTrue(result.valid, msg=f"findings: {result.findings}")

    def test_evidence_anchor_prefers_first_readme_then_smallest_id(self) -> None:
        first, second = sorted(self.model.evidence_records[:2], key=lambda row: str(row.id))
        self.assertLess(str(first.id), str(second.id))
        other = RepositoryPath("docs/guide.md")
        non_readme = (replace(second, source_path=other), replace(first, source_path=other))
        self.assertIsNone(_anchor_evidence_id(()))
        self.assertEqual(_anchor_evidence_id(non_readme), str(first.id))

        readme = RepositoryPath("README.md")
        candidates = (replace(second, source_path=readme), replace(first, source_path=readme))
        self.assertEqual(_anchor_evidence_id((non_readme[1], *candidates)), str(second.id))
        self.assertEqual(_anchor_evidence_id(candidates[::-1]), str(first.id))

    def test_default_assembler_is_the_curated_baseline(self) -> None:
        # run_pipeline with no explicit assembler must produce the curated model.
        self.assertTrue(self.model.domains)
        self.assertEqual(len(self.model.assessments), len(self.model.domains))

    def test_every_domain_has_exactly_one_assessment(self) -> None:
        domain_ids = sorted(str(domain.id) for domain in self.model.domains)
        assessed = sorted(str(a.domain_id) for a in self.model.assessments)
        self.assertEqual(domain_ids, assessed)

    def test_six_target_levels_present(self) -> None:
        self.assertEqual(set(self.model.target_levels), set(TargetLevel))

    def test_published_graph_is_the_registry_graph_with_real_join(self) -> None:
        gate_by_id = {str(gate.id): gate for gate in self.model.hard_gates}
        self.assertEqual(len(gate_by_id), 15)
        self.assertTrue(all(gate_id.startswith("UOS-") for gate_id in gate_by_id))
        self.assertEqual(
            {str(ref) for ref in gate_by_id["UOS-BOOT-003"].dependency_ids},
            {"UOS-BOOT-001", "UOS-BOOT-002", "UOS-CORE-002"},
        )
        graph = build_hard_gate_graph(self.model.hard_gates)
        self.assertEqual(graph.join_gate_ids, ("UOS-BOOT-003",))
        self.assertEqual(
            set(graph.parallel_branches),
            {"backend-runtime", "boot-toolchain", "primitive-object"},
        )

    def test_published_gap_dependencies_follow_the_exact_domain_mapping(self) -> None:
        gates = {gate.id for gate in self.model.hard_gates}
        by_id = {domain.id: domain for domain in self.model.domains}
        dependent = [gap for gap in self.model.gaps if gap.dependencies]
        self.assertTrue(dependent)
        for gap in dependent:
            with self.subTest(gap=gap.id):
                mapped = {
                    ref
                    for domain_id in gap.domain_ids
                    for ref in by_id[domain_id].dependency_gate_ids
                }
                self.assertEqual(set(gap.dependencies), mapped)
                self.assertLessEqual(mapped, gates)
        edges = build_reference_graph(self.model)["edges"]
        self.assertTrue(all(edge["resolved"] for edge in edges if edge["relation"] == "dependency"))
        self.assertEqual(check_table_parity(self.model, render_tables(self.model)), ())

    def test_unknown_gap_dependency_prevents_publication(self) -> None:
        gap = replace(self.model.gaps[0], dependencies=("missing-prerequisite",))
        changed = replace(self.model, gaps=(gap, *self.model.gaps[1:]))
        result = validate_assessment_model(changed)
        self.assertFalse(result.valid)
        self.assertTrue(
            any(
                finding.code == GRF_UNKNOWN_NODE
                and set(finding.object_refs) == {gap.id, "missing-prerequisite"}
                for finding in result.findings
            )
        )

    def test_every_domain_retains_an_explicit_registry_gate_binding(self) -> None:
        for domain in self.model.domains:
            self.assertTrue(domain.dependency_gate_ids, msg=str(domain.id))
        assessment_by_domain = {
            str(assessment.domain_id): assessment
            for assessment in self.model.assessments
        }
        for domain in self.model.domains:
            assessment = assessment_by_domain[str(domain.id)]
            self.assertIn(
                assessment.next_hard_gate_id,
                domain.dependency_gate_ids,
                msg=str(domain.id),
            )


class EvidenceDisciplineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.model = _dry_run_model().model
        cls.domain_by_id = {str(d.id): d for d in cls.model.domains}

    def test_substrate_domains_stay_zero_without_evidence(self) -> None:
        for assessment in self.model.assessments:
            domain = self.domain_by_id[str(assessment.domain_id)]
            if domain.target_level in _SUBSTRATE_LEVELS:
                self.assertEqual(
                    int(assessment.effective_score),
                    0,
                    msg=f"{domain.id} ({domain.target_level.value}) must be 0",
                )
                self.assertEqual(
                    int(assessment.raw_score),
                    0,
                    msg=f"{domain.id} raw must be 0",
                )
                self.assertEqual(
                    assessment.evidence_ids,
                    (),
                    msg=f"{domain.id} must credit no evidence",
                )

    def test_no_capability_exceeds_repository_local_two(self) -> None:
        for assessment in self.model.assessments:
            self.assertLessEqual(
                int(assessment.effective_score),
                int(MaturityScore.REPEATABLE_REPOSITORY_IMPLEMENTATION),
                msg=f"{assessment.domain_id} exceeds repository-local cap 2",
            )

    def test_unsatisfied_evaluator_verdict_is_not_recomputed_as_score_two(self) -> None:
        unsatisfied = [
            assessment
            for assessment in self.model.assessments
            if self.domain_by_id[str(assessment.domain_id)].target_level
            in {
                TargetLevel.T0_HOSTED_ADJACENCY,
                TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
            }
            and "Domain evaluator verdict: unsatisfied" in assessment.rationale
        ]
        self.assertTrue(unsatisfied, "expected explicit unsatisfied evaluator verdicts")
        for assessment in unsatisfied:
            self.assertLessEqual(
                int(assessment.raw_score),
                int(MaturityScore.NARROW_EXPERIMENT),
                msg=f"{assessment.domain_id} ignored its evaluator verdict",
            )

    def test_no_capability_inferred_from_plans(self) -> None:
        # Any assessment that credits no direct evidence must be exactly 0; a
        # positive score is never inferred from plans, prerequisites, or adjacency.
        for assessment in self.model.assessments:
            if not assessment.evidence_ids:
                self.assertEqual(int(assessment.effective_score), 0)
                self.assertEqual(int(assessment.raw_score), 0)

    def test_substrate_non_claims_present(self) -> None:
        joined = "\n".join(self.model.non_claims).lower()
        for token in ("kernel", "driver", "freestanding runtime", "bootable"):
            self.assertIn(token, joined)


class CuratedBaselinePublishTests(unittest.TestCase):
    def test_real_repo_publish_writes_all_artifacts(self) -> None:
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "assessment-output"
            config = PipelineConfig(
                repo_root=_real_repo_root(),
                output_dir=output,
                dry_run=False,
            )
            result = run_pipeline(config)

            self.assertEqual(result.exit_code, EXIT_OK, msg=result.findings)
            self.assertTrue(result.published)
            on_disk = {child.name for child in output.iterdir()}
            self.assertEqual(_PUBLISHED_ARTIFACTS | {OUTPUT_OWNER_MARKER}, on_disk)

    def test_dry_run_publishes_nothing(self) -> None:
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "assessment-output"
            config = PipelineConfig(
                repo_root=_real_repo_root(),
                output_dir=output,
                dry_run=True,
            )
            result = run_pipeline(config)

            self.assertEqual(result.exit_code, EXIT_OK, msg=result.findings)
            self.assertFalse(result.published)
            self.assertEqual(result.written_paths, ())
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
