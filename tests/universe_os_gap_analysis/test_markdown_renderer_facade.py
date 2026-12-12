"""Compatibility and adversarial formatting contracts for the Markdown facade."""

from __future__ import annotations

import hashlib
import inspect
import json
import unittest

from tools.universe_os_gap_analysis import markdown_formatting
from tools.universe_os_gap_analysis import markdown_renderer as facade
from tools.universe_os_gap_analysis import markdown_report
from tools.universe_os_gap_analysis import markdown_sections_core
from tools.universe_os_gap_analysis import markdown_sections_delivery

from .test_validator import build_valid_model


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.markdown_renderer"
_EXPECTED_PUBLIC_NAMES = {
    "ARTIFACT_NAME",
    "AssessmentModel",
    "CapabilityAssessment",
    "CapabilityDomain",
    "EvidenceRecord",
    "EvidenceStatus",
    "ExecutionState",
    "GapEntry",
    "HardGate",
    "Iterable",
    "LocationKind",
    "MATURITY_RUBRIC",
    "NON_ADDITIVE_DISCLAIMER",
    "NON_ADDITIVE_MATURITY_STATEMENT",
    "RenderedArtifact",
    "SourceLocation",
    "TARGET_LEVEL_DEFINITIONS",
    "TargetLevel",
    "UNIVERSE_OS_DEFINITION",
    "annotations",
    "markdown_report",
    "render_markdown",
}
_CONTENT_SHA256 = "f8286b9a270ce27478d9d96861615170f8805ed634aadb4223524795e5e85c6b"
_PROJECTED_IDS_SHA256 = (
    "4417c3b8d9b780884dfa7120910d6807127acefdda722033c65d1dbb45fc0b3f"
)


class MarkdownRendererFacadeTests(unittest.TestCase):
    def test_public_namespace_matches_the_pre_split_module(self) -> None:
        public_names = {name for name in vars(facade) if not name.startswith("_")}
        self.assertEqual(public_names, _EXPECTED_PUBLIC_NAMES)

    def test_facade_reexports_exact_internal_function_objects(self) -> None:
        owners = {
            markdown_report: ("render_markdown", "markdown_report"),
            markdown_sections_core: (
                "_executive_conclusion",
                "_assessment_revision",
                "_source_inventory",
                "_current_baseline",
                "_target_model",
                "_maturity_rubric",
                "_capability_matrix",
            ),
            markdown_sections_delivery: (
                "_gap_register",
                "_hard_gate_graph",
                "_prioritized_roadmap",
                "_evidence_conflicts",
                "_trust_assumptions",
                "_non_claims",
                "_unvalidated_evidence",
            ),
            markdown_formatting: (
                "_gap_priority_key",
                "_dependency_ordered_gates",
                "_citations_for",
                "_cite",
                "_location_label",
                "_reference_tokens",
                "_mermaid_label",
                "_cell",
                "_inline",
            ),
        }
        for owner, names in owners.items():
            for name in names:
                with self.subTest(owner=owner.__name__, name=name):
                    internal = getattr(owner, name)
                    public = getattr(facade, name)
                    self.assertIs(public, internal)
                    self.assertEqual(public.__module__, _PUBLIC_MODULE)
                    self.assertEqual(public.__qualname__, name)

    def test_public_signatures_and_error_messages_remain_stable(self) -> None:
        self.assertEqual(
            str(inspect.signature(facade.render_markdown)),
            "(model: 'AssessmentModel') -> 'RenderedArtifact'",
        )
        self.assertEqual(
            str(inspect.signature(facade.markdown_report)),
            "(model: 'AssessmentModel', *, referenced: 'set[str] | None' = None) -> 'str'",
        )
        for renderer in (facade.render_markdown, facade.markdown_report):
            with self.subTest(renderer=renderer.__name__):
                with self.assertRaisesRegex(
                    TypeError, "^model must be an AssessmentModel$"
                ):
                    renderer(object())  # type: ignore[arg-type]

    def test_golden_bytes_and_projected_ids_keep_pre_split_hashes(self) -> None:
        artifact = facade.render_markdown(build_valid_model())
        self.assertEqual(hashlib.sha256(artifact.content).hexdigest(), _CONTENT_SHA256)
        projected_payload = json.dumps(
            sorted(artifact.projected_ids),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        self.assertEqual(
            hashlib.sha256(projected_payload).hexdigest(), _PROJECTED_IDS_SHA256
        )
        self.assertEqual(len(artifact.projected_ids), 28)
        self.assertTrue(artifact.content.endswith(b"\n"))
        self.assertFalse(artifact.content.endswith(b"\n\n"))

    def test_adversarial_formatting_matches_the_existing_escape_contract(self) -> None:
        cases = {
            "a|b": ("a|b", "a\\|b", "a|b"),
            "a\\b": ("a\\b", "a\\b", "a b"),
            "a\nb": ("a b", "a b", "a b"),
            "a\r\nb": ("a b", "a b", "a b"),
            "a\tb": ("a b", "a b", "a b"),
            'a"[b]': ('a"[b]', 'a"[b]', "a'(b)"),
            "  a   b  ": ("a b", "a b", "a b"),
            "<script>|x": ("<script>|x", "<script>\\|x", "<script>|x"),
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(markdown_formatting._inline(value), expected[0])
                self.assertEqual(markdown_formatting._cell(value), expected[1])
                self.assertEqual(markdown_formatting._mermaid_label(value), expected[2])

    def test_referenced_set_population_matches_artifact_projection(self) -> None:
        model = build_valid_model()
        referenced = {"caller-owned-sentinel"}
        report = facade.markdown_report(model, referenced=referenced)
        artifact = facade.render_markdown(model)
        self.assertEqual(report.encode("utf-8"), artifact.content)
        self.assertEqual(
            referenced,
            set(artifact.projected_ids) | {"caller-owned-sentinel"},
        )


if __name__ == "__main__":
    unittest.main()
