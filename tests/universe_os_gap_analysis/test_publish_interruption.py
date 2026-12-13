"""Recover real on-disk generations after a publisher stops during a state change."""

from __future__ import annotations

import io
import multiprocessing
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from tools.universe_os_gap_analysis import publish_transaction as transaction

from .test_publish_transaction import (
    _artifact,
    _atomic_commit,
    _snapshot,
    _transactions,
)


def _reject() -> None:
    raise RuntimeError("publication refused")


def _stop_publisher(output: Path, stage: str) -> None:
    """Exit a spawned child at a filesystem boundary, without running cleanup."""

    workspace = transaction.publication_workspace(output)

    def interrupt(event: str, args: tuple[object, ...]) -> None:
        if event not in {"os.rmdir", "os.rename"}:
            return
        if not isinstance(args[0], (str, bytes)):
            return
        path = Path(os.fsdecode(args[0]))
        if path.parent != workspace:
            return
        if (
            stage == "installed"
            and event == "os.rename"
            and path.name.startswith("pending-")
            and isinstance(args[1], (str, bytes))
            and Path(os.fsdecode(args[1])).name.startswith("committed-")
        ):
            os._exit(88)
        if (
            stage == "cleanup"
            and event == "os.rmdir"
            and path.name.startswith(("pending-", "building-"))
            and not any(path.iterdir())
        ):
            os._exit(88)

    sys.addaudithook(interrupt)
    _atomic_commit(
        output,
        (_artifact("assessment.json", b"interrupted"),),
        pre_commit_check=_reject if stage == "cleanup" else None,
    )
    raise AssertionError("publisher missed the requested interruption")


class PublishInterruptionTests(unittest.TestCase):
    def test_rejected_publication_preserves_output_after_cleanup_interruption(self) -> None:
        self._check_interruption("cleanup", had_old=True)

    def test_interrupted_first_install_is_rolled_back_before_a_new_check(self) -> None:
        self._check_interruption("installed", had_old=False)

    def test_interrupted_replacement_restores_old_output_before_a_new_check(self) -> None:
        self._check_interruption("installed", had_old=True)

    def _check_interruption(self, stage: str, *, had_old: bool) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory).resolve() / "reports"
            if had_old:
                _atomic_commit(
                    output,
                    (_artifact("assessment.json", b"previous"), _artifact("old.csv", b"old")),
                )
            previous = _snapshot(output)
            worker = multiprocessing.get_context("spawn").Process(
                target=_stop_publisher, args=(output, stage)
            )
            worker.start()
            try:
                worker.join(30)
                self.assertEqual(worker.exitcode, 88)
            finally:
                if worker.is_alive():
                    worker.kill()
                    worker.join(10)
                worker.close()
            self.assertEqual(len(_transactions(output)), 1)
            if stage == "installed":
                self.assertEqual(_snapshot(output), {"assessment.json": b"interrupted"})
            else:
                self.assertEqual(_snapshot(output), previous)

            def check_restored() -> None:
                self.assertEqual(output.exists(), had_old)
                self.assertEqual(_snapshot(output), previous)
                _reject()

            with self.assertRaisesRegex(RuntimeError, "publication refused"):
                _atomic_commit(
                    output,
                    (_artifact("assessment.json", b"refused"),),
                    pre_commit_check=check_restored,
                )
            self.assertEqual(output.exists(), had_old)
            self.assertEqual(_snapshot(output), previous)
            self.assertEqual(_transactions(output), ())
            _atomic_commit(output, (_artifact("assessment.json", b"accepted"),))
            self.assertEqual(_snapshot(output), {"assessment.json": b"accepted"})
            self.assertEqual(_transactions(output), ())

    def test_ambiguous_legacy_journal_cannot_claim_an_installed_output(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            _atomic_commit(output, (_artifact("assessment.json", b"previous"),))
            legacy = transaction.publication_workspace(output) / "pending-legacy"
            legacy.mkdir()
            with self.assertRaises(transaction._PublishRecoveryError) as captured:
                _atomic_commit(output, (_artifact("assessment.json", b"replacement"),))
            self.assertEqual(captured.exception.recovery_path, legacy)
            self.assertFalse(captured.exception.committed)
            self.assertTrue(legacy.is_dir())
            self.assertEqual(_snapshot(output), {"assessment.json": b"previous"})

    def test_sync_error_after_staging_rename_does_not_strand_a_pending_install(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            _atomic_commit(output, (_artifact("assessment.json", b"previous"),))
            original = transaction._fsync_directory
            injected = False

            def fail_once(directory: Path) -> None:
                nonlocal injected
                if (
                    not injected
                    and directory == transaction.publication_workspace(output)
                    and any(p.name.startswith("pending-") for p in directory.iterdir())
                ):
                    injected = True
                    raise OSError("staging rename sync failed")
                original(directory)

            with (
                mock.patch.object(transaction, "_fsync_directory", fail_once),
                self.assertRaisesRegex(OSError, "staging rename sync failed"),
            ):
                _atomic_commit(output, (_artifact("assessment.json", b"replacement"),))
            self.assertTrue(injected)
            self.assertEqual(_snapshot(output), {"assessment.json": b"previous"})
            self.assertEqual(_transactions(output), ())

    def test_cleanup_interruption_propagates_and_leaves_only_disposable_state(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            _atomic_commit(output, (_artifact("assessment.json", b"previous"),))
            with (
                mock.patch.object(transaction, "_discard_building", side_effect=KeyboardInterrupt),
                self.assertRaises(KeyboardInterrupt),
            ):
                _atomic_commit(
                    output,
                    (_artifact("assessment.json", b"rejected"),),
                    pre_commit_check=_reject,
                )
            (leftover,) = _transactions(output)
            self.assertTrue(leftover.name.startswith("building-"))
            self.assertEqual(_snapshot(output), {"assessment.json": b"previous"})
            _atomic_commit(output, (_artifact("assessment.json", b"accepted"),))
            self.assertEqual(_snapshot(output), {"assessment.json": b"accepted"})
            self.assertEqual(_transactions(output), ())

    def test_damaged_or_conflicting_markers_cannot_authorize_a_rollback(self) -> None:
        for markers in (
            {"first-install": b"0\n"},
            {"had-old": b"1\n", "first-install": b"1\n"},
            {"had-old": b""},
        ):
            with self.subTest(markers=markers), TemporaryDirectory() as directory:
                output = Path(directory) / "reports"
                _atomic_commit(output, (_artifact("assessment.json", b"previous"),))
                pending = transaction.publication_workspace(output) / "pending-ambiguous"
                pending.mkdir()
                for name, content in markers.items():
                    (pending / name).write_bytes(content)
                with self.assertRaises(transaction._PublishRecoveryError):
                    _atomic_commit(output, (_artifact("assessment.json", b"replacement"),))
                self.assertEqual(_snapshot(output), {"assessment.json": b"previous"})
                self.assertEqual(_snapshot(pending), markers)

    def test_unreadable_backup_is_never_treated_as_an_absent_backup(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            _atomic_commit(output, (_artifact("assessment.json", b"previous"),))
            pending = transaction.publication_workspace(output) / "pending-backup"
            pending.mkdir()
            (pending / "new").mkdir()
            (pending / "had-old").write_bytes(b"1\n")
            backup = pending / "old"
            output.rename(backup)
            original = Path.lstat

            def deny_backup(path: Path) -> os.stat_result:
                if path == backup:
                    raise PermissionError("backup is unavailable")
                return original(path)

            with (
                mock.patch.object(Path, "lstat", deny_backup),
                self.assertRaisesRegex(transaction._PublishRecoveryError, "backup is unavailable"),
            ):
                _atomic_commit(output, (_artifact("assessment.json", b"replacement"),))
            self.assertEqual(_snapshot(backup), {"assessment.json": b"previous"})
            self.assertFalse(output.exists())
            with self.assertRaisesRegex(RuntimeError, "publication refused"):
                _atomic_commit(
                    output,
                    (_artifact("assessment.json", b"rejected"),),
                    pre_commit_check=_reject,
                )
            self.assertEqual(_snapshot(output), {"assessment.json": b"previous"})
            self.assertEqual(_transactions(output), ())

    def test_syncs_each_staged_directory_once_before_its_parent(self) -> None:
        with TemporaryDirectory() as directory:
            building = Path(directory)
            synced = []
            sync = transaction._fsync_directory

            def observe(path: Path) -> None:
                sync(path)
                synced.append(path.relative_to(building).as_posix())

            with mock.patch.object(transaction, "_fsync_directory", observe):
                transaction._stage_generation(
                    building,
                    (
                        _artifact("nested/more/one.json", b"one"),
                        _artifact("nested/more/two.json", b"two"),
                        _artifact("nested/index.csv", b"three"),
                        _artifact("index.md", b"four"),
                    ),
                )
            self.assertEqual(synced, ["new/nested/more", "new/nested", "new", "."])

    def test_directory_sync_failure_aborts_before_moving_output(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            _atomic_commit(output, (_artifact("index.md", b"original"),))
            sync = transaction._fsync_directory

            def fail_nested(path: Path) -> None:
                if path.name == "nested":
                    raise OSError("could not sync staged directory")
                sync(path)

            with (
                mock.patch.object(transaction, "_fsync_directory", fail_nested),
                self.assertRaisesRegex(OSError, "could not sync staged directory"),
            ):
                _atomic_commit(output, (_artifact("nested/new.md", b"replacement"),))
            self.assertEqual(_snapshot(output), {"index.md": b"original"})
            self.assertEqual(_transactions(output), ())

    def test_unexpected_pending_content_prevents_recovery_without_removing_files(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            _atomic_commit(output, (_artifact("assessment.json", b"previous"),))
            pending = transaction.publication_workspace(output) / "pending-unrecognized"
            pending.mkdir()
            (pending / "first-install").write_bytes(b"1\n")
            (pending / "notes").write_bytes(b"preserve")
            with self.assertRaisesRegex(transaction._PublishRecoveryError, "unexpected content"):
                _atomic_commit(output, (_artifact("assessment.json", b"replacement"),))
            self.assertEqual(_snapshot(output), {"assessment.json": b"previous"})
            self.assertEqual((pending / "notes").read_bytes(), b"preserve")

    def test_failed_retirement_sync_reports_the_remaining_directory(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            _atomic_commit(output, (_artifact("assessment.json", b"previous"),))
            replace = transaction._replace_and_sync

            def fail_after_rename(source: Path, destination: Path) -> None:
                replace(source, destination)
                if destination.name.startswith("building-"):
                    raise OSError("transaction retirement interrupted")

            with (
                mock.patch.object(transaction, "_replace_and_sync", fail_after_rename),
                self.assertRaises(transaction._PublishRecoveryError) as captured,
            ):
                _atomic_commit(
                    output,
                    (_artifact("assessment.json", b"rejected"),),
                    pre_commit_check=_reject,
                )
            self.assertFalse(captured.exception.committed)
            self.assertIsInstance(captured.exception.__cause__, RuntimeError)
            (leftover,) = _transactions(output)
            self.assertTrue(leftover.name.startswith("building-"))
            self.assertEqual(captured.exception.recovery_path, leftover)
            self.assertEqual(_snapshot(output), {"assessment.json": b"previous"})
            _atomic_commit(output, (_artifact("assessment.json", b"accepted"),))
            self.assertEqual(_snapshot(output), {"assessment.json": b"accepted"})
            self.assertEqual(_transactions(output), ())

    def test_partial_file_write_fails_staging(self) -> None:
        class ShortFile(io.FileIO):
            def write(self, data: bytes) -> int | None:
                return super().write(data[:-1])

        def short_file(path: Path, mode: str) -> ShortFile:
            return ShortFile(path, mode)

        with TemporaryDirectory() as directory:
            building = Path(directory)
            with (
                mock.patch.object(Path, "open", short_file),
                self.assertRaisesRegex(OSError, "incomplete artifact write"),
            ):
                transaction._stage_generation(building, (_artifact("report", b"content"),))
            self.assertEqual((building / "new" / "report").read_bytes(), b"conten")
