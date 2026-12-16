"""Worktree-fingerprint integration cases loaded by ``test_revision``."""

from __future__ import annotations

import errno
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
from tools.universe_os_gap_analysis.identifiers import RepositoryPath
from tools.universe_os_gap_analysis.models import ExcludedPath
from tools.universe_os_gap_analysis.revision import RevisionBinder, RevisionBindingError

from .test_revision import _create_repository, _git


class SnapshotDirectoryTests(unittest.TestCase):
    def test_siblings_share_directory_opens_but_read_each_payload(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = (b"lib/a/one", b"lib/a/two", b"lib/b/one", b"other")
            for path in paths:
                file = root / path.decode()
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(path)
            provider = WorktreeFingerprintProvider()
            with mock.patch.object(os, "open", wraps=os.open) as observed:
                entries = provider._snapshot(root, paths, frozenset(paths))
            opened = [call.args[0] for call in observed.call_args_list]
            self.assertEqual([entry.path for entry in entries], list(paths))
            self.assertEqual(
                [entry.content_digest for entry in entries],
                [hashlib.sha256(path).digest() for path in paths],
            )
            for name in (b"lib", b"a", b"b"):
                self.assertEqual(opened.count(name), 1)
            self.assertEqual(opened.count(b"one"), 2)

    def test_snapshots_remain_independent_across_deep_paths_and_missing_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            parent = Path(*(f"level{i}" for i in range(16)))
            (root / parent).mkdir(parents=True)
            file = root / parent / "item"
            file.write_bytes(b"old")
            entries = tuple((parent / name).as_posix().encode() for name in ("item", "missing"))
            provider = WorktreeFingerprintProvider()
            first = provider._snapshot(root, entries, frozenset(entries))
            file.write_bytes(b"new")
            second = provider._snapshot(root, entries, frozenset(entries))
            self.assertEqual(first[0].content_digest, hashlib.sha256(b"old").digest())
            self.assertEqual(second[0].content_digest, hashlib.sha256(b"new").digest())
            self.assertEqual(first[1], second[1])
            self.assertEqual(second[1].kind, "missing")

    def test_deep_directory_failure_closes_all_open_handles(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            parent = Path(*(f"dir{i}" for i in range(16)))
            (root / parent).mkdir(parents=True)
            path = (parent / "absent" / "file").as_posix().encode()
            opened: list[int] = []
            open_file = os.open

            def observe(name: bytes | Path, flags: int, *, dir_fd: int | None = None) -> int:
                fd = open_file(name, flags, dir_fd=dir_fd)
                opened.append(fd)
                return fd

            provider = WorktreeFingerprintProvider()
            with (
                mock.patch.object(os, "open", side_effect=observe),
                self.assertRaises(RevisionBindingError) as raised,
            ):
                provider._snapshot(root, (path,), frozenset({path}))
            self.assertEqual(raised.exception.code, "REV-PATH-ESCAPE")
            self.assertEqual(raised.exception.operation, "read-worktree-entry")
            self.assertIsInstance(raised.exception.__cause__, FileNotFoundError)
            self.assertTrue(opened)
            for fd in set(opened):
                with self.assertRaises(OSError) as closed:
                    os.fstat(fd)
                self.assertEqual(closed.exception.errno, errno.EBADF)

    def test_moved_parent_is_rechecked_before_the_next_sibling(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for parent in ("original", "replacement"):
                folder = root / parent / "nested"
                folder.mkdir(parents=True)
                (folder / "one").write_bytes(b"first")
                (folder / "two").write_bytes(parent.encode())
            paths = (b"original/nested/one", b"original/nested/two")
            provider = WorktreeFingerprintProvider()
            read = provider._read_regular

            def move_after_read(
                parent_fd: int, name: bytes, path: bytes, before: os.stat_result
            ) -> fingerprint_module._EntrySnapshot:
                entry = read(parent_fd, name, path, before)
                if path == paths[0]:
                    (root / "original").rename(root / "old")
                    (root / "replacement").rename(root / "original")
                return entry

            with mock.patch.object(provider, "_read_regular", side_effect=move_after_read):
                result = provider._snapshot(root, paths, frozenset(paths))
            self.assertEqual(result[1].content_digest, hashlib.sha256(b"replacement").digest())


class WorktreeFingerprintIntegrationTests(unittest.TestCase):
    def test_path_parsing_is_reused_only_within_one_capture(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            (root / "notes.txt").write_text("local\n", encoding="utf-8")
            provider = WorktreeFingerprintProvider()

            with (
                mock.patch.object(provider, "_git", wraps=provider._git) as git,
                mock.patch.object(provider, "_parse_paths", wraps=provider._parse_paths) as parse,
            ):
                first = provider.capture(root, ())
                second = provider.capture(root, ())

            self.assertEqual(first, second)
            commands = [call.args[1] for call in git.call_args_list]
            self.assertEqual(commands, ["ls-files", "ls-files", "diff"] * 6)
            self.assertEqual(
                [call.args[1] for call in parse.call_args_list],
                ["tracked", "untracked"] * 2,
            )

    def test_renaming_an_untracked_file_between_reads_invalidates_the_capture(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _create_repository(root)
            original = root / "one.txt"
            original.write_text("one\n", encoding="utf-8")

            class RenameAfterRead(WorktreeFingerprintProvider):
                def _snapshot(
                    self, root: Path, paths: tuple[bytes, ...], tracked: frozenset[bytes]
                ) -> tuple[fingerprint_module._EntrySnapshot, ...]:
                    entries = super()._snapshot(root, paths, tracked)
                    if original.exists():
                        original.rename(root / "two.txt")
                    return entries

            with self.assertRaises(RevisionBindingError) as raised:
                RenameAfterRead().capture(root, ())
            self.assertEqual(raised.exception.code, "REV-FINGERPRINT-DRIFT")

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
                        path=RepositoryPath("assessment"),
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

            def fail_tracked(
                path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
                flags: int,
                mode: int = 0o777,
                *,
                dir_fd: int | None = None,
            ) -> int:
                if path == b"tracked.txt" and dir_fd is not None:
                    raise PermissionError("injected read denial")
                return original_open(path, flags, mode, dir_fd=dir_fd)

            with (
                mock.patch.object(fingerprint_module.os, "open", side_effect=fail_tracked),
                self.assertRaises(RevisionBindingError) as raised,
            ):
                RevisionBinder().bind(root)
            self.assertEqual(raised.exception.code, "REV-FINGERPRINT-READ")

    def test_collection_drift_fails_closed(self) -> None:
        class MutatingProvider(WorktreeFingerprintProvider):
            def __init__(self) -> None:
                super().__init__()
                self.snapshots = 0

            def _snapshot(
                self, root: Path, paths: tuple[bytes, ...], tracked: frozenset[bytes]
            ) -> tuple[fingerprint_module._EntrySnapshot, ...]:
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
