"""Strict parsing tests for exclusion-aware repository cleanliness."""

from __future__ import annotations

import unittest

from tools.universe_os_gap_analysis.models import ExcludedPath
from tools.universe_os_gap_analysis.revision import RevisionBindingError
from tools.universe_os_gap_analysis.revision_status import status_is_clean


def _excluded(path: str) -> ExcludedPath:
    return ExcludedPath(path=path, reason="generated output", rule_version="1")


class RevisionStatusTests(unittest.TestCase):
    def test_empty_status_is_clean(self) -> None:
        self.assertTrue(status_is_clean(b"", ()))

    def test_non_excluded_entry_is_dirty(self) -> None:
        self.assertFalse(
            status_is_clean(b" M source/file.py\0", (_excluded("artifacts"),))
        )

    def test_documented_type_and_submodule_states_are_not_parse_errors(self) -> None:
        self.assertFalse(status_is_clean(b" T source/link\0", ()))
        self.assertFalse(status_is_clean(b" m vendor/submodule\0", ()))

    def test_entries_below_exact_exclusions_are_clean(self) -> None:
        status = (
            b"?? artifacts/assessment.json\0"
            b"?? .assessment-publish-key/publish.lock\0"
        )
        self.assertTrue(
            status_is_clean(
                status,
                (_excluded("artifacts"), _excluded(".assessment-publish-key")),
            )
        )

    def test_exclusion_prefix_collision_remains_dirty(self) -> None:
        self.assertFalse(
            status_is_clean(
                b"?? artifacts-old/assessment.json\0", (_excluded("artifacts"),)
            )
        )

    def test_rename_and_copy_with_both_paths_excluded_are_clean(self) -> None:
        status = (
            b"R  artifacts/new.json\0artifacts/old.json\0"
            b" C .assessment-publish-key/new\0artifacts/source.json\0"
        )
        self.assertTrue(
            status_is_clean(
                status,
                (_excluded("artifacts"), _excluded(".assessment-publish-key")),
            )
        )

    def test_rename_from_exclusion_into_source_tree_remains_dirty(self) -> None:
        self.assertFalse(
            status_is_clean(
                b"R  source/new.py\0artifacts/old.json\0",
                (_excluded("artifacts"),),
            )
        )

    def test_rename_from_source_tree_into_exclusion_remains_dirty(self) -> None:
        self.assertFalse(
            status_is_clean(
                b"R  artifacts/new.json\0source/old.py\0",
                (_excluded("artifacts"),),
            )
        )

    def test_malformed_status_fails_closed(self) -> None:
        malformed = (
            b"?? artifacts/file",
            b"? artifacts/file\0",
            b"??:artifacts/file\0",
            b"ZZ artifacts/file\0",
            b"?? \0",
            b"   artifacts/file\0",
            b"R  artifacts/new\0",
            b"?? \xff\0",
            b"?? artifacts/../source.py\0",
            b" M source/file.py\0malformed\0",
        )
        for status in malformed:
            with self.subTest(status=status):
                with self.assertRaises(RevisionBindingError) as captured:
                    status_is_clean(status, (_excluded("artifacts"),))
                self.assertEqual(captured.exception.code, "REV-STATUS-PARSE")
                self.assertEqual(
                    captured.exception.operation, "parse-git-status"
                )


if __name__ == "__main__":
    unittest.main()
