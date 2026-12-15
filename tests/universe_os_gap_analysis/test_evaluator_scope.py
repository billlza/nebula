"""Scope-admission regressions for the shared declarative evaluator."""

from __future__ import annotations

import unittest
from collections.abc import Iterator
from dataclasses import replace

from tools.universe_os_gap_analysis.claim_guard import guard_evidence
from tools.universe_os_gap_analysis.evaluator import (
    ChecklistEvaluator,
    ChecklistItem,
    EvidenceLayer,
)
from tools.universe_os_gap_analysis.evaluators.boot_specs import BOOT_CHAIN_SPECS
from tools.universe_os_gap_analysis.evaluators.boot_types import BootGateSpec
from tools.universe_os_gap_analysis.language_evaluator import (
    LANGUAGE_TYPE_SYSTEM_CHECKLIST,
    evaluate_language_type_system,
)
from tools.universe_os_gap_analysis.models import (
    EvidenceKind,
    EvidenceStatus,
    TargetLevel,
    VerificationState,
)

from .test_language_evaluator import _bundle, _record


class MarkerMatchingTests(unittest.TestCase):
    def test_literal_markers_preserve_record_identity_and_checklist_order(self) -> None:
        first = _record(claim_key="DB:Ä", claim="Alpha", source_path="one.nb")
        second = _record(claim_key="ALPHA", claim="Unicode 文本", source_path="two.nb")
        unrelated = _record(claim_key="other", claim="no match", source_path="other.nb")
        bundle = _bundle([second, unrelated, first])
        spec = BOOT_CHAIN_SPECS[0]
        overlap = replace(spec, markers=("alpha", "pha", "alpha"))
        boundary = replace(spec, markers=("ä\nalpha",))
        exact = replace(spec, markers=("文本",))
        missing = replace(spec, markers=("ALPHA", "a.*a"))
        empty = replace(spec, markers=())
        items = (overlap, boundary, exact, missing, empty, overlap)
        groups = tuple(bundle.match_checklist(iter(items)))
        expected = ((second, first), (first,), (second,), (), (), (second, first))
        self.assertEqual(groups, tuple(zip(items, expected, strict=True)))
        for (item, matches), original, records in zip(groups, items, expected, strict=True):
            self.assertIs(item, original)
            for record, source in zip(matches, records, strict=True):
                self.assertIs(record, source)

    def test_catalog_groups_preserve_order_across_batch_boundaries(self) -> None:
        first = _record(claim_key="α", claim="Alpha", source_path="one.nb")
        second = _record(claim_key="ALPHA", claim="Beta", source_path="two.nb")
        unrelated = [
            _record(claim_key=f"k-{n}", claim="unrelated", source_path="other.nb")
            for n in range(128)
        ]
        bundle = _bundle([second, *unrelated, first])
        item = BOOT_CHAIN_SPECS[0]
        alpha = replace(item, markers=("pha", "alpha", "alpha"))
        beta = replace(item, markers=("beta",))
        empty = replace(item, markers=())
        catalog = (alpha, beta, empty) * 23
        expected = ((second, first), (second,), ()) * 23
        groups = tuple(bundle.match_checklist(catalog))
        self.assertEqual(groups, tuple(zip(catalog, expected, strict=True)))
        for (found, matches), original, records in zip(groups, catalog, expected, strict=True):
            self.assertIs(found, original)
            for record, source in zip(matches, records, strict=True):
                self.assertIs(record, source)

    def test_matching_an_iterator_does_not_read_ahead(self) -> None:
        item = replace(BOOT_CHAIN_SPECS[0], markers=("yes",))
        record = _record(claim_key="one", claim="yes", source_path="one.nb")

        def catalog() -> Iterator[BootGateSpec]:
            yield item
            raise ValueError("unavailable catalog entry")

        matches = _bundle([record]).match_checklist(catalog())
        self.assertEqual(next(matches), (item, (record,)))
        with self.assertRaisesRegex(ValueError, "unavailable catalog entry"):
            next(matches)

    def test_matching_does_not_share_claim_text_between_runs(self) -> None:
        item = replace(BOOT_CHAIN_SPECS[0], markers=("present",))
        before = _record(claim_key="same", claim="present", source_path="a.nb")
        after = replace(before, claim="gone")
        self.assertEqual(list(_bundle([before]).match_checklist([item])), [(item, (before,))])
        self.assertEqual(list(_bundle([after]).match_checklist([item])), [(item, ())])
        self.assertEqual(list(_bundle([]).match_checklist([item])), [(item, ())])
        self.assertEqual(list(_bundle([before]).match_checklist([])), [])


class DeclarativeEvaluatorScopeTests(unittest.TestCase):
    def test_directory_root_descendants_and_gate_only_matches_remain_separate(self) -> None:
        item = ChecklistItem(
            key="paths",
            title="Paths",
            aspect="language-semantics",
            specification_paths=("spec/", "spec/body.md"),
            compatibility_policy_paths=("spec/body.md",),
            test_gate_refs=("TST-001",),
            acceptance_evidence=("spec and test",),
        )
        checklist = replace(LANGUAGE_TYPE_SYSTEM_CHECKLIST, items=(item,))
        root = _record(claim_key="root", source_path="spec")
        body = _record(claim_key="body", source_path="spec/body.md")
        gate = _record(claim_key="case:TST-001:status", source_path="tests/case")
        other = _record(claim_key="other", source_path="specs/body.md")
        records = [root, body, gate, other]
        for order in (records, records[::-1]):
            draft = ChecklistEvaluator().evaluate(checklist, _bundle(order))
            (finding,) = draft.findings
            self.assertEqual(
                finding.evidence_by_layer,
                {
                    EvidenceLayer.SPECIFICATION: tuple(sorted((root.id, body.id))),
                    EvidenceLayer.COMPATIBILITY_POLICY: (body.id,),
                    EvidenceLayer.TEST_GATE: (gate.id,),
                },
            )
            self.assertNotIn(other.id, draft.domain.evidence_ids)

    def test_partial_guard_overrides_only_its_own_record_in_one_evaluation(self) -> None:
        spec = _record(claim_key="language", source_path="spec/language_core.md")
        grammar = _record(
            claim_key="grammar", source_path="spec/grammar.ebnf", status=EvidenceStatus.PLANNED
        )
        guarded = guard_evidence(_bundle([spec]))
        (claim,) = guarded.claims
        guarded = replace(guarded, claims=(replace(claim, status=EvidenceStatus.UNSUPPORTED),))
        bundle = _bundle([spec, grammar])
        evaluator = ChecklistEvaluator()
        for guard, status in (
            (guarded, EvidenceStatus.PLANNED),
            (None, EvidenceStatus.EXPERIMENTAL),
        ):
            draft = evaluator.evaluate(LANGUAGE_TYPE_SYSTEM_CHECKLIST, bundle, guard)
            finding = draft.finding_for("lexical-rules")
            assert finding is not None
            self.assertIs(finding.current_status, status)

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
