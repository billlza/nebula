"""Check final reports independently of their own manifest and validity flag."""

from __future__ import annotations

import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.universe_os_gap_analysis import final_validation as final
from tools.universe_os_gap_analysis.final_validation_artifacts import (
    check_manifest_digests,
    parse_json,
)
from tools.universe_os_gap_analysis.final_validation_contract import FindingSink
from tools.universe_os_gap_analysis.json_renderer import (
    ASSESSMENT_JSON_ARTIFACT_NAME,
    ASSESSMENT_SCHEMA_ARTIFACT_NAME,
)
from tools.universe_os_gap_analysis.manifest import MANIFEST_ARTIFACT_NAME
from tools.universe_os_gap_analysis.markdown_renderer import ARTIFACT_NAME as MARKDOWN
from tools.universe_os_gap_analysis.models import MaturityScore
from tools.universe_os_gap_analysis.table_renderer import (
    CAPABILITY_MATRIX_JSON,
    GAP_REGISTER_CSV,
    GAP_REGISTER_JSON,
)

from .test_final_validation import (
    _committed_artifacts_dir,
    _copy_artifacts,
    _rehash_manifest,
)
from .test_validator import build_valid_model


class ScoreInputTests(unittest.TestCase):
    def test_no_numeric_coercion(self) -> None:
        model = build_valid_model()
        assessment = model.assessments[0]
        gate = model.hard_gates[0]
        for value in (True, False, 1.0, 0.5, "1", None, -1, 6):
            for obj, field in (
                (gate, "maturity_score"),
                (assessment, "raw_score"),
                (assessment, "effective_score"),
            ):
                with self.subTest(field=field, value=value), self.assertRaisesRegex(
                    ValueError, "maturity score must be an integer from 0 through 5"
                ):
                    replace(obj, **{field: value})

    def test_integer_and_enum_entries_still_round_trip(self) -> None:
        gate = build_valid_model().hard_gates[0]
        for score in MaturityScore:
            for value in (int(score), score):
                self.assertIs(replace(gate, maturity_score=value).maturity_score, score)


class ManifestValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        directory = _committed_artifacts_dir()
        cls.raw = {name: (directory / name).read_bytes() for name in final.REQUIRED_ARTIFACTS}

    def test_manifest_is_a_complete_one_to_one_record(self) -> None:
        original = json.loads(self.raw[MANIFEST_ARTIFACT_NAME])
        records = original["artifacts"]
        first, *rest = records
        for changes in (
            {"artifacts": []},
            {"artifacts": rest},
            {"artifacts": [*records, first]},
            {"artifacts": [*records, None]},
            {"artifacts": [dict(first, sizeBytes="0"), *rest]},
            {"artifacts": [dict(first, sizeBytes=True), *rest]},
            {"artifacts": [{k: v for k, v in first.items() if k != "sizeBytes"}, *rest]},
            {"digestAlgorithm": "unsupported"},
            {"schemaVersion": "unsupported"},
        ):
            with self.subTest(change=list(changes), count=len(changes.get("artifacts", []))):
                sink = FindingSink()
                check_manifest_digests(original | changes, self.raw, sink)
                self.assertFalse(sink.result().valid)
                self.assertIn("14.7", sink.result().requirement_refs())

    def test_parse_rejects_non_objects_duplicate_keys_and_non_finite_numbers(self) -> None:
        for content in (
            b"null",
            b"[]",
            b'{"a": {"b": 1, "b": 1}}',
            b'{"a": NaN}',
            b'{"a": Infinity}',
            b'{"a": 1e500}',
        ):
            with self.subTest(content=content):
                sink = FindingSink()
                parse_json(content, MANIFEST_ARTIFACT_NAME, sink)
                self.assertIn(final.FV_ARTIFACT_CORRUPT, sink.result().codes())


class FinalReportInputTests(unittest.TestCase):
    def setUp(self) -> None:
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.directory = _copy_artifacts(Path(workspace.name) / "artifacts")

    def reject(self, code: str) -> None:
        _rehash_manifest(self.directory)
        result = final.validate_final_report(self.directory)
        self.assertFalse(result.valid)
        self.assertIn(code, result.codes())
        self.assertNotIn(final.FV_DIGEST_MISMATCH, result.codes())

    def test_manifest_cannot_be_null(self) -> None:
        (self.directory / MANIFEST_ARTIFACT_NAME).write_bytes(b"null")
        result = final.validate_final_report(self.directory)
        self.assertIn(final.FV_ARTIFACT_CORRUPT, result.codes())

    def test_external_schema_cannot_replace_the_versioned_contract(self) -> None:
        (self.directory / ASSESSMENT_SCHEMA_ARTIFACT_NAME).write_bytes(b"{}")
        self.reject(final.FV_SCHEMA_INVALID)

    def test_markdown_requires_valid_utf8(self) -> None:
        with (self.directory / MARKDOWN).open("ab") as output:
            output.write(b"\xff")
        self.reject(final.FV_ARTIFACT_CORRUPT)

    def test_reject_inconsistent_validation_results(self) -> None:
        path = self.directory / ASSESSMENT_JSON_ARTIFACT_NAME
        document = json.loads(path.read_bytes())
        document["assessment"]["validation"]["valid"] = False
        path.write_text(json.dumps(document), encoding="utf-8")
        self.reject(final.FV_MODEL_NOT_VALID)

    def test_malformed_section_returns_a_finding(self) -> None:
        path = self.directory / ASSESSMENT_JSON_ARTIFACT_NAME
        document = json.loads(path.read_bytes())
        document["assessment"]["domains"] = 1
        path.write_text(json.dumps(document), encoding="utf-8")
        self.reject(final.FV_MODEL_NOT_VALID)

    def test_all_published_scores_must_be_valid_integers(self) -> None:
        path = self.directory / ASSESSMENT_JSON_ARTIFACT_NAME
        for group, field, value in (
            ("assessments", "rawScore", 0.5),
            ("assessments", "effectiveScore", False),
            ("hardGates", "maturityScore", "1"),
        ):
            with self.subTest(field=field):
                document = json.loads((_committed_artifacts_dir() / path.name).read_bytes())
                document["assessment"][group][0][field] = value
                path.write_text(json.dumps(document), encoding="utf-8")
                self.reject(final.FV_MODEL_NOT_VALID)

    def test_duplicate_csv_record_is_not_a_set_match(self) -> None:
        path = self.directory / GAP_REGISTER_CSV
        with path.open("ab") as output:
            output.write(path.read_bytes().splitlines(keepends=True)[1])
        self.reject(final.FV_TABLE_CSV_JSON_MISMATCH)

    def test_changed_csv_field_with_unchanged_key(self) -> None:
        path = self.directory / GAP_REGISTER_CSV
        content = path.read_bytes()
        self.assertIn(b"Language_Gap", content)
        path.write_bytes(content.replace(b"Language_Gap", b"Implementation_Gap", 1))
        self.reject(final.FV_TABLE_CSV_JSON_MISMATCH)

    def test_json_table_value_must_match_model_independently_of_csv(self) -> None:
        for artifact, column in (
            (CAPABILITY_MATRIX_JSON, "rawScore"),
            (GAP_REGISTER_JSON, "claimRisk"),
        ):
            with self.subTest(name=artifact):
                path = self.directory / artifact
                original = path.read_bytes()
                table = json.loads(original)
                row = table["rows"][0]
                row[column] = (row[column] + 1) % 6
                path.write_text(json.dumps(table), encoding="utf-8")
                self.reject(final.FV_MODEL_NOT_VALID)
                path.write_bytes(original)

    def test_json_row_with_an_omitted_identifier(self) -> None:
        path = self.directory / CAPABILITY_MATRIX_JSON
        table = json.loads(path.read_bytes())
        extra = dict(table["rows"][0])
        del extra["domainId"]
        table["rows"].append(extra)
        path.write_text(json.dumps(table), encoding="utf-8")
        self.reject(final.FV_ARTIFACT_CORRUPT)

    def test_resolved_flags_and_missing_references_match_the_model(self) -> None:
        path = self.directory / ASSESSMENT_JSON_ARTIFACT_NAME
        document = json.loads(path.read_bytes())
        edges = document["referenceGraph"]["edges"]
        edge = next(item for item in edges if not item["resolved"])
        edge["resolved"] = True
        path.write_text(json.dumps(document), encoding="utf-8")
        self.reject(final.FV_MODEL_NOT_VALID)

        edge["resolved"] = False
        edges.remove(edge)
        path.write_text(json.dumps(document), encoding="utf-8")
        self.reject(final.FV_MODEL_NOT_VALID)

    def test_model_and_matrix_scores_cannot_diverge(self) -> None:
        path = self.directory / CAPABILITY_MATRIX_JSON
        document = json.loads(path.read_bytes())
        row = document["rows"][0]
        row["rawScore"] = float(row["rawScore"])
        path.write_text(json.dumps(document), encoding="utf-8")
        self.reject(final.FV_MODEL_NOT_VALID)

    def test_modified_narrative_with_the_same_anchors(self) -> None:
        path = self.directory / MARKDOWN
        content = path.read_bytes()
        self.assertTrue(content.startswith(b"# Nebula Universe OS Gap Analysis\n"))
        path.write_bytes(content.replace(b"# Nebula", b"# Revised Nebula", 1))
        self.reject(final.FV_MODEL_NOT_VALID)

    def test_noncanonical_derived_fields_are_not_silently_repaired(self) -> None:
        path = self.directory / ASSESSMENT_JSON_ARTIFACT_NAME
        document = json.loads(path.read_bytes())
        document["assessment"]["revision"]["evidenceAxes"]["currentWorktree"]["origin"] = "other"
        path.write_text(json.dumps(document), encoding="utf-8")
        self.reject(final.FV_MODEL_NOT_VALID)

    def test_accept_csv_crlf_but_require_declared_columns(self) -> None:
        csv_path = self.directory / GAP_REGISTER_CSV
        csv_path.write_bytes(csv_path.read_bytes().replace(b"\n", b"\r\n"))
        _rehash_manifest(self.directory)
        self.assertTrue(final.validate_final_report(self.directory).valid)
        path = self.directory / GAP_REGISTER_JSON
        table = json.loads(path.read_bytes())
        table["columns"].reverse()
        path.write_text(json.dumps(table), encoding="utf-8")
        self.reject(final.FV_ARTIFACT_CORRUPT)

    def test_incorrect_type_in_manifest_revision(self) -> None:
        path = self.directory / MANIFEST_ARTIFACT_NAME
        manifest = json.loads(path.read_bytes())
        manifest["revision"]["commitId"] = None
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.reject(final.FV_REVISION_MISMATCH)

    def test_out_of_range_utc_conversion_returns_a_finding(self) -> None:
        path = self.directory / ASSESSMENT_JSON_ARTIFACT_NAME
        document = json.loads(path.read_bytes())
        document["assessment"]["revision"]["assessedAtUtc"] = "0001-01-01T00:00:00+01:00"
        path.write_text(json.dumps(document), encoding="utf-8")
        self.reject(final.FV_MODEL_NOT_VALID)

    def test_unknown_table_members_are_rejected(self) -> None:
        path = self.directory / GAP_REGISTER_JSON
        table = json.loads(path.read_bytes())
        table["extraRows"] = []
        path.write_text(json.dumps(table), encoding="utf-8")
        self.reject(final.FV_ARTIFACT_CORRUPT)

    def test_invalid_reference_types_are_not_rendered_as_identifiers(self) -> None:
        path = self.directory / CAPABILITY_MATRIX_JSON
        table = json.loads(path.read_bytes())
        for value in (None, True, [["invalid"]], [{"id": "invalid"}]):
            with self.subTest(value=value):
                table["rows"][0]["evidenceRefs"] = value
                path.write_text(json.dumps(table), encoding="utf-8")
                self.reject(final.FV_ARTIFACT_CORRUPT)
