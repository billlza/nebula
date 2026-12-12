"""Worktree-fingerprint integration cases loaded by ``test_revision``."""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.universe_os_gap_analysis import fingerprint as fingerprint_module
from tools.universe_os_gap_analysis.fingerprint import (
    OUTPUT_EXCLUSION_REASON,
    OUTPUT_EXCLUSION_RULE_VERSION,
    WorktreeFingerprintProvider,
)
from tools.universe_os_gap_analysis.models import ExcludedPath
from tools.universe_os_gap_analysis.revision import RevisionBinder, RevisionBindingError

from .test_revision import _create_repository, _git


class WorktreeFingerprintIntegrationTests(unittest.TestCase):
    def test_tracked_and_untracked_hashes_are_independent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            (root / "local.txt").write_text("one\n", encoding="utf-8")
            first = RevisionBinder().bind(root)

            (root / "local.txt").write_text("two\n", encoding="utf-8")
            second = RevisionBinder().bind(root)
            self.assertNotEqual(first.worktree_fingerprint, second.worktree_fingerprint)
            self.assertEqual(first.tracked_diff_hash, second.tracked_diff_hash)
            self.assertEqual(first.untracked_path_set_hash, second.untracked_path_set_hash)

            (root / "tracked.txt").write_text("changed\n", encoding="utf-8")
            third = RevisionBinder().bind(root)
            self.assertNotEqual(second.tracked_diff_hash, third.tracked_diff_hash)
            self.assertEqual(second.untracked_path_set_hash, third.untracked_path_set_hash)

    def test_untracked_path_set_uses_utf8_byte_order_and_length_prefixes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            names = ("é.txt", "z.txt", "alpha.txt")
            for name in names:
                (root / name).write_text(name, encoding="utf-8")

            revision = RevisionBinder().bind(root)
            digest = hashlib.sha256()
            for path in sorted(name.encode("utf-8") for name in names):
                digest.update(len(path).to_bytes(8, "big"))
                digest.update(path)
            self.assertEqual(revision.untracked_path_set_hash, digest.hexdigest())

    def test_explicit_output_is_excluded_and_records_rule_path_and_reason(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            output = root / "assessment"
            output.mkdir()
            artifact = output / "assessment.json"
            artifact.write_text('{"generation":1}\n', encoding="utf-8")

            first = RevisionBinder().bind(root, (output,))
            artifact.write_text('{"generation":2}\n', encoding="utf-8")
            second = RevisionBinder().bind(root, (output,))

            self.assertTrue(first.worktree_clean)
            self.assertTrue(second.worktree_clean)
            self.assertEqual(first.worktree_fingerprint, second.worktree_fingerprint)
            self.assertEqual(first.untracked_path_set_hash, second.untracked_path_set_hash)
            self.assertEqual(
                first.excluded_paths,
                (
                    ExcludedPath(
                        path="assessment",
                        reason=OUTPUT_EXCLUSION_REASON,
                        rule_version=OUTPUT_EXCLUSION_RULE_VERSION,
                    ),
                ),
            )

    def test_output_exclusion_cannot_hide_tracked_product_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            output = root / "assessment"
            output.mkdir()
            (output / "product.txt").write_text("tracked\n", encoding="utf-8")
            _git(root, "add", "assessment/product.txt")
            _git(root, "commit", "-m", "tracked product content")

            with self.assertRaises(RevisionBindingError) as raised:
                RevisionBinder().bind(root, (output,))
            self.assertEqual(raised.exception.code, "REV-EXCLUSION-PRODUCT-SOURCE")

    def test_output_exclusion_cannot_hide_untracked_source_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            output = root / "assessment"
            output.mkdir()
            (output / "smuggled.py").write_text("print('hi')\n", encoding="utf-8")

            with self.assertRaises(RevisionBindingError) as raised:
                RevisionBinder().bind(root, (output,))
            self.assertEqual(raised.exception.code, "REV-EXCLUSION-PRODUCT-SOURCE")

    def test_file_kind_participates_independently_of_content_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            (root / "regular").write_text("payload", encoding="utf-8")
            with_regular = RevisionBinder().bind(root)

            (root / "regular").unlink()
            try:
                (root / "regular").symlink_to("payload")
            except OSError as error:
                self.skipTest(f"symbolic links unavailable: {error}")
            with_symlink = RevisionBinder().bind(root)
            self.assertNotEqual(with_regular.worktree_fingerprint, with_symlink.worktree_fingerprint)

    def test_output_symlink_escape_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            _create_repository(root)
            output = root / "assessment"
            try:
                output.symlink_to(Path(outside), target_is_directory=True)
            except OSError as error:
                self.skipTest(f"symbolic links unavailable: {error}")
            with self.assertRaises(RevisionBindingError) as raised:
                RevisionBinder().bind(root, (output,))
            self.assertEqual(raised.exception.code, "REV-PATH-ESCAPE")

    def test_output_symlink_cannot_hide_in_repository_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            target = root / "generated-assessment"
            target.mkdir()
            (target / "assessment.json").write_text("{}\n", encoding="utf-8")
            output = root / "assessment"
            try:
                output.symlink_to(target, target_is_directory=True)
            except OSError as error:
                self.skipTest(f"symbolic links unavailable: {error}")
            with self.assertRaises(RevisionBindingError) as raised:
                RevisionBinder().bind(root, (output,))
            self.assertEqual(raised.exception.code, "REV-EXCLUSION-INVALID")

    def test_symlink_hashes_link_bytes_without_following_target(self) -> None:
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            _create_repository(root)
            target = Path(outside) / "target.txt"
            target.write_text("first\n", encoding="utf-8")
            link = root / "external-link"
            try:
                link.symlink_to(target)
            except OSError as error:
                self.skipTest(f"symbolic links unavailable: {error}")
            first = RevisionBinder().bind(root)
            target.write_text("second and different\n", encoding="utf-8")
            second = RevisionBinder().bind(root)
            self.assertEqual(first.worktree_fingerprint, second.worktree_fingerprint)

    def test_mode_bits_participate_in_worktree_fingerprint(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            first = RevisionBinder().bind(root)
            tracked = root / "tracked.txt"
            tracked.chmod(tracked.stat().st_mode | 0o100)
            second = RevisionBinder().bind(root)
            self.assertNotEqual(first.worktree_fingerprint, second.worktree_fingerprint)

    def test_file_read_failure_is_a_structured_rev_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            original_open = os.open

            def fail_tracked(path: object, *args: object, **kwargs: object) -> int:
                if path == b"tracked.txt" and "dir_fd" in kwargs:
                    raise PermissionError("injected read denial")
                return original_open(path, *args, **kwargs)  # type: ignore[arg-type]

            with mock.patch.object(fingerprint_module.os, "open", side_effect=fail_tracked):
                with self.assertRaises(RevisionBindingError) as raised:
                    RevisionBinder().bind(root)
            self.assertEqual(raised.exception.code, "REV-FINGERPRINT-READ")

    def test_collection_drift_fails_closed(self) -> None:
        class MutatingProvider(WorktreeFingerprintProvider):
            def __init__(self) -> None:
                super().__init__()
                self.snapshots = 0

            def _snapshot(
                self, root: Path, paths: tuple[bytes, ...], tracked: frozenset[bytes]
            ):  # type: ignore[no-untyped-def]
                result = super()._snapshot(root, paths, tracked)
                self.snapshots += 1
                if self.snapshots == 1:
                    (root / "tracked.txt").write_text("drifted\n", encoding="utf-8")
                return result

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            with self.assertRaises(RevisionBindingError) as raised:
                RevisionBinder(fingerprint_provider=MutatingProvider()).bind(root)
            self.assertEqual(raised.exception.code, "REV-FINGERPRINT-DRIFT")
