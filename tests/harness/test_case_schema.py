from __future__ import annotations

import json
import tempfile
import textwrap
import unittest
from pathlib import Path

from tests.lib.case_loader import CaseLoadError, load_cases
from tests.lib.ci_shards import ci_shard, estimated_seconds

REPO_ROOT = Path(__file__).resolve().parents[2]
TESTS_ROOT = REPO_ROOT / "tests"
CASES_ROOT = TESTS_ROOT / "cases"


class CaseSchemaTests(unittest.TestCase):
    def _write_manifest(self, cases_root: Path, manifest: str) -> Path:
        case_dir = cases_root / "check" / "CHK-SCHEMA-TEST"
        case_dir.mkdir(parents=True)
        case_path = case_dir / "case.toml"
        case_path.write_text(textwrap.dedent(manifest).strip() + "\n", encoding="utf-8")
        return case_path

    def _assert_load_error(self, manifest: str, expected: str) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-case-schema-") as temp_dir:
            cases_root = Path(temp_dir) / "cases"
            self._write_manifest(cases_root, manifest)
            with self.assertRaises(CaseLoadError) as raised:
                load_cases(cases_root)
            self.assertIn(expected, str(raised.exception))

    @staticmethod
    def _single_step_manifest(extra: str = "") -> str:
        return f"""
            id = "CHK-SCHEMA-TEST"
            suite = "check"
            command = "check"
            source = "fixtures/smoke.nb"
            {extra}
        """

    def test_repository_inventory_loads_every_manifest(self) -> None:
        manifest_paths = sorted(CASES_ROOT.glob("**/case.toml"))
        cases = load_cases(CASES_ROOT)

        self.assertGreaterEqual(len(manifest_paths), 733)
        self.assertEqual(len(manifest_paths), len(cases))
        self.assertEqual(
            {str(path) for path in manifest_paths},
            {case["path"] for case in cases},
        )

    def test_four_way_shards_are_complete_disjoint_and_stable(self) -> None:
        all_cases = load_cases(CASES_ROOT)
        all_ids = [case["id"] for case in all_cases]
        shard_ids = [
            [case["id"] for case in load_cases(CASES_ROOT, shard=(index, 4))]
            for index in range(1, 5)
        ]

        flattened = [case_id for shard in shard_ids for case_id in shard]
        self.assertEqual(len(all_ids), len(flattened))
        self.assertEqual(len(flattened), len(set(flattened)))
        self.assertEqual(set(all_ids), set(flattened))
        for index, actual in enumerate(shard_ids):
            self.assertEqual(all_ids[index::4], actual)
        self.assertLessEqual(
            max(len(shard) for shard in shard_ids)
            - min(len(shard) for shard in shard_ids),
            1,
        )

    def test_ci_shards_cover_each_case_once_and_keep_order(self) -> None:
        cases = load_cases(CASES_ROOT)
        ids = [case["id"] for case in cases]
        for count in (4, 7):
            with self.subTest(shard_count=count):
                shards = [
                    load_cases(CASES_ROOT, shard=(index, count), balance_shards=True)
                    for index in range(1, count + 1)
                ]
                self.assertEqual(ids, sorted(case["id"] for shard in shards for case in shard))
                self.assertLessEqual(max(map(len, shards)) - min(map(len, shards)), 1)
                for index, shard in enumerate(shards, start=1):
                    actual = [case["id"] for case in shard]
                    self.assertEqual(actual, sorted(actual))
                    repeated = ci_shard(cases, index, count)
                    self.assertEqual(actual, [case["id"] for case in repeated])
                costs = [sum(map(estimated_seconds, shard)) for shard in shards]
                costs[0] += 100
                self.assertLessEqual(max(costs) - min(costs), max(map(estimated_seconds, cases)))

    def test_balanced_sharding_preserves_filtered_and_partial_batches(self) -> None:
        cases = load_cases(CASES_ROOT, suite="bench", filter_glob="BEN-00[1-5]-*")
        ids = [case["id"] for case in cases]
        self.assertEqual(len(ids), 5)
        for count in (1, 3, 4, 7):
            shards = [ci_shard(cases, i, count) for i in range(1, count + 1)]
            self.assertEqual(ids, sorted(case["id"] for shard in shards for case in shard))
            self.assertLessEqual(max(map(len, shards)) - min(map(len, shards)), 1)

    def test_chk_121_uses_real_structured_diagnostic_assertion(self) -> None:
        cases = load_cases(CASES_ROOT, suite="check", filter_glob="CHK-121-*")

        self.assertEqual(1, len(cases))
        self.assertEqual(
            [
                {
                    "code": "NBL-PAR900",
                    "message": "invalid digit in numeric literal",
                    "severity": "error",
                    "stage": "build",
                    "category": "parser",
                    "risk": "high",
                }
            ],
            cases[0]["steps"][0]["expect_diag"],
        )

    def test_unknown_top_level_field_fails_closed(self) -> None:
        self._assert_load_error(
            self._single_step_manifest(
                'expect_substrings = ["invalid digit in numeric literal"]'
            ),
            "top-level: unknown field: `expect_substrings`",
        )

    def test_unknown_step_field_fails_closed(self) -> None:
        self._assert_load_error(
            """
            id = "CHK-SCHEMA-TEST"
            suite = "check"

            [[steps]]
            kind = "shell"
            run = "exit 0"
            expect_substrings = ["ignored"]
            """,
            "steps[0]: unknown field: `expect_substrings`",
        )

    def test_exact_field_types_are_required(self) -> None:
        invalid_fields = (
            ("expect_rc = true", "`expect_rc` must be int, got bool"),
            ('timeout = "10"', "`timeout` must be int, got str"),
            ("timeout = 0", "`timeout` must be greater than zero"),
            ("timeout = -1", "`timeout` must be greater than zero"),
            ('args = "--diag-format"', "`args` must be list, got str"),
            ('args = ["--diag-format", 1]', "`args` must be str, got int"),
            ('description = 7', "`description` must be str, got int"),
            ('tags = "schema"', "`tags` must be list, got str"),
            ('expect_diag = ["NBL-PAR900"]', "`expect_diag` must be dict, got str"),
            ('expect_diag = [{ code = 900 }]', "`code` must be str, got int"),
        )
        for field, expected in invalid_fields:
            with self.subTest(field=field):
                self._assert_load_error(self._single_step_manifest(field), expected)

    def test_diagnostic_alias_conflicts_fail_closed(self) -> None:
        self._assert_load_error(
            self._single_step_manifest(
                """
                expect_diag = []
                expect_diagnostics = []
                """
            ),
            "diagnostic assertion aliases conflict: `expect_diag` and `expect_diagnostics`",
        )
        self._assert_load_error(
            """
            id = "CHK-SCHEMA-TEST"
            suite = "check"

            [[steps]]
            kind = "shell"
            run = "exit 0"
            forbid_diag = []
            forbid_diagnostics = []
            """,
            "diagnostic assertion aliases conflict: `forbid_diag` and `forbid_diagnostics`",
        )

    def test_diagnostic_matchers_reject_unknown_and_empty_specs(self) -> None:
        self._assert_load_error(
            self._single_step_manifest('expect_diag = [{ cod = "NBL-PAR900" }]'),
            "unknown field: `cod`",
        )
        self._assert_load_error(
            self._single_step_manifest("expect_diag = [{}]"),
            "diagnostic matcher must not be empty",
        )

    def test_path_fields_reject_escape_and_nonportable_forms(self) -> None:
        invalid_sources = (
            "/tmp/escape.nb",
            "../escape.nb",
            "fixtures/../escape.nb",
            "fixtures//escape.nb",
            "fixtures\\escape.nb",
            "C:/escape.nb",
        )
        for source in invalid_sources:
            with self.subTest(source=source):
                self._assert_load_error(
                    f"""
                    id = "CHK-SCHEMA-TEST"
                    suite = "check"
                    command = "check"
                    source = {json.dumps(source)}
                    """,
                    "`source` must",
                )

        self._assert_load_error(
            self._single_step_manifest('must_exist = ["work/../../escape"]'),
            "`must_exist` must not contain empty or dot path segments",
        )

    def test_description_tags_and_aliases_are_preserved(self) -> None:
        manifest = self._single_step_manifest(
            """
            description = "schema metadata"
            tags = ["schema", "fast"]
            expect_diagnostics = [{ code = "NBL-PAR900" }]
            forbid_diagnostics = [{ severity = "warning" }]
            """
        )
        with tempfile.TemporaryDirectory(prefix="nebula-case-schema-") as temp_dir:
            cases_root = Path(temp_dir) / "cases"
            self._write_manifest(cases_root, manifest)
            case = load_cases(cases_root)[0]

        self.assertEqual("schema metadata", case["description"])
        self.assertEqual(["schema", "fast"], case["tags"])
        self.assertEqual([{"code": "NBL-PAR900"}], case["steps"][0]["expect_diag"])
        self.assertEqual([{"severity": "warning"}], case["steps"][0]["forbid_diag"])

    def test_missing_required_identity_and_invalid_step_shape_fail(self) -> None:
        self._assert_load_error(
            """
            suite = "check"
            command = "check"
            source = "fixtures/smoke.nb"
            """,
            "missing required field: `id`",
        )
        self._assert_load_error(
            """
            id = "CHK-SCHEMA-TEST"
            suite = "check"
            steps = ["not-a-table"]
            """,
            "`step` must be dict, got str",
        )


if __name__ == "__main__":
    unittest.main()
