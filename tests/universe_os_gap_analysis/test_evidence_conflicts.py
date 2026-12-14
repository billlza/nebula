from __future__ import annotations

import copy
import operator
import pickle
import unittest
from dataclasses import asdict, replace

from tools.universe_os_gap_analysis import (
    EvidenceBundle,
    EvidenceConflictDetector,
    detect_evidence_conflicts,
)
from tools.universe_os_gap_analysis.identifiers import reference, stable_id
from tools.universe_os_gap_analysis.models import (
    ConfidenceRating,
    EvidenceConflict,
    EvidenceKind,
    EvidenceRecord,
    EvidenceScope,
    EvidenceStatus,
    LocationKind,
    RevisionOrigin,
    SourceLocation,
    VerificationState,
)
from tools.universe_os_gap_analysis.serialization import stable_json_dumps

_REVISION_REF = reference("revision-conflict-test")


def _record(
    *,
    claim_key: str,
    status: EvidenceStatus,
    source_path: str,
    location_value: str | None = None,
) -> EvidenceRecord:
    """Build a minimal, schema-valid EvidenceRecord for conflict tests."""

    anchor = location_value if location_value is not None else f"File:{source_path}"
    return EvidenceRecord(
        id=stable_id("evidence", claim_key, source_path, status.value),
        claim_key=claim_key,
        claim=f"{status.value} claim for {claim_key} at {source_path}.",
        status=status,
        source_path=source_path,
        location=SourceLocation(kind=LocationKind.HEADING, value=anchor),
        revision_ref=_REVISION_REF,
        origin=RevisionOrigin.CURRENT_WORKTREE,
        evidence_kind=EvidenceKind.SOURCE,
        confidence=ConfidenceRating.MEDIUM,
        scope=EvidenceScope(),
        limitations=(),
        trust_assumptions=(),
        verification_state=VerificationState.NOT_RUN,
    )


def _bundle(records: list[EvidenceRecord]) -> EvidenceBundle:
    by_claim_key: dict[str, tuple[EvidenceRecord, ...]] = {}
    for record in records:
        by_claim_key.setdefault(record.claim_key, ())
        by_claim_key[record.claim_key] += (record,)
    return EvidenceBundle(records=tuple(records), by_claim_key=by_claim_key)


class EvidenceIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self.key = "cap:backend"
        self.implemented = _record(
            claim_key=self.key,
            status=EvidenceStatus.EXPERIMENTAL,
            source_path="spec/compiler_pipeline.md",
        )
        self.unsupported = _record(
            claim_key=self.key,
            status=EvidenceStatus.UNSUPPORTED,
            source_path="docs/universeos/kernel_boundary.md",
        )
        self.records = (self.implemented, self.unsupported)

    def test_rejects_incomplete_misplaced_and_substituted_evidence(self) -> None:
        stale = replace(self.unsupported, status=EvidenceStatus.EXPERIMENTAL)
        extra = replace(self.unsupported, id=stable_id("evidence", "outside"))
        indexes = (
            {},
            {self.key: (self.implemented,)},
            {"other": self.records},
            {self.key: self.records, "other": ()},
            {self.key: (self.implemented, stale)},
            {self.key: (self.implemented, self.implemented)},
            {self.key: (*self.records, extra)},
        )
        for index in indexes:
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "by_claim_key"):
                EvidenceBundle(records=self.records, by_claim_key=index)

    def test_dataclass_export_preserves_record_and_index_shapes(self) -> None:
        bundle = _bundle(list(self.records))
        expected = tuple(asdict(record) for record in self.records)
        self.assertEqual(
            asdict(bundle),
            {"records": expected, "by_claim_key": {self.key: expected}},
        )
        self.assertEqual(copy.deepcopy(bundle.by_claim_key), {self.key: self.records})

    def test_index_rejects_mutating_dictionary_operations(self) -> None:
        for method, arguments in (
            ("__init__", ({self.key: ()},)),
            ("__setitem__", (self.key, ())),
            ("__delitem__", (self.key,)),
            ("__ior__", ({self.key: ()},)),
            ("clear", ()),
            ("pop", (self.key,)),
            ("popitem", ()),
            ("setdefault", ("extra", ())),
            ("update", ({self.key: ()},)),
        ):
            bundle = _bundle(list(self.records))
            with self.subTest(method=method), self.assertRaises(TypeError):
                getattr(bundle.by_claim_key, method)(*arguments)
            self.assertEqual(bundle.records_for(self.key), self.records)

    def test_conflict_survives_source_mutation_and_copies(self) -> None:
        index = {self.key: self.records[::-1]}
        bundle = EvidenceBundle(records=self.records, by_claim_key=index)
        index.clear()
        for candidate in (
            bundle,
            copy.deepcopy(bundle),
            pickle.loads(pickle.dumps(bundle, protocol=4)),
            pickle.loads(pickle.dumps(bundle, protocol=5)),
        ):
            with self.subTest(candidate=candidate):
                with self.assertRaises(TypeError):
                    operator.setitem(candidate.by_claim_key, self.key, (self.implemented,))
                self.assertEqual(candidate.records_for(self.key), self.records[::-1])
                self.assertEqual(candidate.records, self.records)
                self.assertEqual(candidate.records_for("absent"), ())
                (conflict,) = detect_evidence_conflicts(candidate)
                self.assertEqual(set(conflict.locations), {r.location for r in self.records})
                self.assertTrue(conflict.blocking)
                self.assertEqual(stable_json_dumps(candidate), stable_json_dumps(bundle))


class EvidenceConflictDetectionTests(unittest.TestCase):
    def test_bundle_rejects_duplicate_evidence_ids_before_evaluation(self) -> None:
        original = _record(
            claim_key="cap:duplicate",
            status=EvidenceStatus.EXPERIMENTAL,
            source_path="spec/compiler_pipeline.md",
        )
        conflicting = replace(
            original,
            status=EvidenceStatus.UNSUPPORTED,
            origin=RevisionOrigin.TAGGED_RELEASE,
        )
        with self.assertRaisesRegex(ValueError, "duplicate evidence IDs"):
            _bundle([original, conflicting])

    def test_implemented_versus_unsupported_is_a_symmetric_conflict(self) -> None:
        implemented = _record(
            claim_key="cap:backend",
            status=EvidenceStatus.EXPERIMENTAL,
            source_path="spec/compiler_pipeline.md",
        )
        unsupported = _record(
            claim_key="cap:backend",
            status=EvidenceStatus.UNSUPPORTED,
            source_path="docs/universeos/kernel_boundary.md",
        )
        conflicts = detect_evidence_conflicts(_bundle([implemented, unsupported]))
        self.assertEqual(len(conflicts), 1)
        conflict = conflicts[0]
        self.assertIsInstance(conflict, EvidenceConflict)
        self.assertEqual(conflict.claim_key, "cap:backend")
        # No inferred winner and confidence forced Low (structural on the model).
        self.assertIsNone(conflict.winner)
        self.assertIs(conflict.confidence, ConfidenceRating.LOW)
        # Every conflicting record id and location is preserved (lossless).
        self.assertEqual(
            set(conflict.evidence_ids),
            {reference(implemented.id), reference(unsupported.id)},
        )
        self.assertEqual(
            set(conflict.incompatible_values),
            {EvidenceStatus.EXPERIMENTAL.value, EvidenceStatus.UNSUPPORTED.value},
        )
        self.assertEqual(len(conflict.locations), 2)
        # A present-tense implementation claim is involved, so the conflict blocks.
        self.assertTrue(conflict.blocking)

    def test_planned_versus_unsupported_conflict_is_not_blocking(self) -> None:
        planned = _record(
            claim_key="cap:userspace",
            status=EvidenceStatus.PLANNED,
            source_path="ROADMAP.md",
        )
        unsupported = _record(
            claim_key="cap:userspace",
            status=EvidenceStatus.UNSUPPORTED,
            source_path="docs/universeos/kernel_boundary.md",
        )
        conflicts = detect_evidence_conflicts(_bundle([planned, unsupported]))
        self.assertEqual(len(conflicts), 1)
        # No implemented/current claim participates, so it is not blocking.
        self.assertFalse(conflicts[0].blocking)

    def test_same_polarity_tiers_do_not_conflict(self) -> None:
        repo_preview = _record(
            claim_key="package:widgets",
            status=EvidenceStatus.REPO_PREVIEW,
            source_path="official/widgets/nebula.toml",
        )
        installed_preview = _record(
            claim_key="package:widgets",
            status=EvidenceStatus.INSTALLED_PREVIEW,
            source_path="docs/support_matrix.md",
        )
        conflicts = detect_evidence_conflicts(_bundle([repo_preview, installed_preview]))
        # Distinct implemented tiers are scope-differentiated, not incompatible.
        self.assertEqual(conflicts, ())

    def test_unknown_is_neutral_and_never_conflicts(self) -> None:
        implemented = _record(
            claim_key="gate:UOS-DOC-001",
            status=EvidenceStatus.EXPERIMENTAL,
            source_path="docs/universeos/gate_registry.md",
        )
        unknown = _record(
            claim_key="gate:UOS-DOC-001",
            status=EvidenceStatus.UNKNOWN,
            source_path="docs/universeos/architecture.md",
        )
        conflicts = detect_evidence_conflicts(_bundle([implemented, unknown]))
        self.assertEqual(conflicts, ())

    def test_single_assertive_record_is_not_a_conflict(self) -> None:
        implemented = _record(
            claim_key="cap:solo",
            status=EvidenceStatus.COMPILER_TOOLING_GA,
            source_path="README.md",
        )
        conflicts = detect_evidence_conflicts(_bundle([implemented]))
        self.assertEqual(conflicts, ())

    def test_three_way_disagreement_is_lossless(self) -> None:
        records = [
            _record(
                claim_key="cap:triple",
                status=EvidenceStatus.EXPERIMENTAL,
                source_path="spec/abi_layout.md",
            ),
            _record(
                claim_key="cap:triple",
                status=EvidenceStatus.PLANNED,
                source_path="ROADMAP.md",
            ),
            _record(
                claim_key="cap:triple",
                status=EvidenceStatus.UNSUPPORTED,
                source_path="docs/universeos/kernel_boundary.md",
            ),
        ]
        conflicts = detect_evidence_conflicts(_bundle(records))
        self.assertEqual(len(conflicts), 1)
        conflict = conflicts[0]
        self.assertEqual(
            set(conflict.evidence_ids), {reference(r.id) for r in records}
        )
        self.assertEqual(len(conflict.locations), 3)

    def test_detection_is_order_independent_across_permutations(self) -> None:
        import itertools

        records = [
            _record(
                claim_key="cap:perm",
                status=EvidenceStatus.EXPERIMENTAL,
                source_path="spec/compiler_pipeline.md",
            ),
            _record(
                claim_key="cap:perm",
                status=EvidenceStatus.UNSUPPORTED,
                source_path="docs/universeos/kernel_boundary.md",
            ),
            _record(
                claim_key="other:cap",
                status=EvidenceStatus.PLANNED,
                source_path="ROADMAP.md",
            ),
            _record(
                claim_key="other:cap",
                status=EvidenceStatus.BACKEND_SDK_GA,
                source_path="RELEASE_NOTES_v1.0.0.md",
            ),
        ]
        baseline = detect_evidence_conflicts(_bundle(records))
        self.assertEqual(len(baseline), 2)
        baseline_repr = stable_json_dumps(baseline)
        for permutation in itertools.permutations(records):
            result = detect_evidence_conflicts(_bundle(list(permutation)))
            self.assertEqual(stable_json_dumps(result), baseline_repr)

    def test_detector_rejects_non_bundle_input(self) -> None:
        with self.assertRaises(TypeError):
            EvidenceConflictDetector().detect(object())  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
