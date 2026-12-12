"""Recovery, workspace security, durability, and concurrency contracts."""

from __future__ import annotations

import multiprocessing
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from tools.universe_os_gap_analysis import publish_transaction as transaction
from tools.universe_os_gap_analysis.model_builder import _atomic_commit

from .test_publish_transaction import _artifact, _snapshot, _transactions


def _process_publish(
    output: str,
    label: str,
    entered: multiprocessing.synchronize.Event,
    release: multiprocessing.synchronize.Event,
) -> None:
    def hold_lock() -> None:
        entered.set()
        if not release.wait(10):
            raise TimeoutError(f"{label} publish was not released")

    _atomic_commit(
        output,
        (
            _artifact("assessment.json", label.encode()),
            _artifact("assessment.manifest.json", f"manifest-{label}".encode()),
        ),
        pre_commit_check=hold_lock,
    )


class PublishTransactionRecoveryTests(unittest.TestCase):
    def test_failed_rollback_retains_state_and_next_publish_recovers_it(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            _atomic_commit(output, (_artifact("assessment.json", b"old"),))
            real_replace = transaction._replace_and_sync

            def fail_install_and_rollback(source: Path, destination: Path) -> None:
                if source.name in {"new", "old"} and destination == output.resolve():
                    raise OSError(f"injected {source.name} move failure")
                real_replace(source, destination)

            with mock.patch.object(
                transaction, "_replace_and_sync", fail_install_and_rollback
            ):
                with self.assertRaises(transaction._PublishRecoveryError) as captured:
                    _atomic_commit(output, (_artifact("assessment.json", b"failed"),))

            recovery_path = captured.exception.recovery_path
            self.assertFalse(captured.exception.committed)
            self.assertTrue(recovery_path.is_dir())
            self.assertEqual(
                _snapshot(recovery_path / "old"), {"assessment.json": b"old"}
            )
            self.assertFalse(output.exists())

            _atomic_commit(output, (_artifact("assessment.json", b"recovered-new"),))
            self.assertEqual(_snapshot(output), {"assessment.json": b"recovered-new"})
            self.assertEqual(_transactions(output), ())

    def test_committed_cleanup_failure_is_explicit_and_recovered_next_time(
        self,
    ) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            _atomic_commit(output, (_artifact("assessment.json", b"old"),))
            real_remove = transaction._remove_transaction

            def fail_committed_cleanup(path: Path) -> None:
                if path.name.startswith("committed-"):
                    raise OSError("injected cleanup failure")
                real_remove(path)

            with mock.patch.object(
                transaction, "_remove_transaction", fail_committed_cleanup
            ):
                with self.assertRaises(transaction._PublishRecoveryError) as captured:
                    _atomic_commit(output, (_artifact("assessment.json", b"new"),))

            self.assertTrue(captured.exception.committed)
            self.assertEqual(_snapshot(output), {"assessment.json": b"new"})
            self.assertTrue(captured.exception.recovery_path.is_dir())

            _atomic_commit(output, (_artifact("assessment.json", b"newer"),))
            self.assertEqual(_snapshot(output), {"assessment.json": b"newer"})
            self.assertEqual(_transactions(output), ())

    def test_artifact_paths_cannot_escape_or_conflict(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            outside = Path(directory) / "escape.txt"
            for artifacts in (
                (_artifact("../escape.txt", b"escape"),),
                (_artifact("parent", b"file"), _artifact("parent/child", b"child")),
                (_artifact("Report.json", b"one"), _artifact("report.json", b"two")),
                (_artifact("CON.txt", b"reserved"),),
                (_artifact("trailing. ", b"invalid"),),
            ):
                with self.subTest(names=tuple(item.name for item in artifacts)):
                    with self.assertRaises(ValueError):
                        _atomic_commit(output, artifacts)
            self.assertFalse(outside.exists())
            self.assertFalse(output.exists())

    def test_workspace_is_exact_same_filesystem_and_isolated_per_output(self) -> None:
        with TemporaryDirectory() as directory:
            parent = Path(directory)
            first = parent / "first-output"
            second = parent / "second-output"
            first_workspace = transaction.publication_workspace(first)
            second_workspace = transaction.publication_workspace(second)

            self.assertEqual(first_workspace.parent, first.parent.resolve())
            self.assertEqual(second_workspace.parent, second.parent.resolve())
            self.assertNotEqual(first_workspace, second_workspace)

            _atomic_commit(first, (_artifact("assessment.json", b"first"),))
            _atomic_commit(second, (_artifact("assessment.json", b"second"),))
            self.assertEqual(
                {path.resolve() for path in parent.iterdir()},
                {
                    first.resolve(),
                    second.resolve(),
                    first_workspace.resolve(),
                    second_workspace.resolve(),
                },
            )

    def test_non_owned_workspace_content_is_never_reused_or_removed(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            workspace = transaction.publication_workspace(output)
            workspace.mkdir(mode=0o700)
            workspace.chmod(0o700)
            source_like = workspace / "tracked_source.py"
            source_like.write_text("important = True\n", encoding="utf-8")

            with self.assertRaisesRegex(OSError, "refusing to claim"):
                _atomic_commit(output, (_artifact("assessment.json", b"new"),))

            self.assertEqual(
                source_like.read_text(encoding="utf-8"), "important = True\n"
            )
            self.assertFalse(output.exists())

    @unittest.skipIf(os.name == "nt", "POSIX workspace modes do not apply on Windows")
    def test_group_or_world_accessible_workspace_is_rejected(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            workspace = transaction.publication_workspace(output)
            workspace.mkdir(mode=0o770)
            workspace.chmod(0o770)

            with self.assertRaisesRegex(PermissionError, "group or world"):
                _atomic_commit(output, (_artifact("assessment.json", b"new"),))

            self.assertFalse(output.exists())
            self.assertEqual(tuple(workspace.iterdir()), ())

    @unittest.skipIf(os.name == "nt", "symlink creation may require Windows privileges")
    def test_output_symlink_is_rejected_without_following_it(self) -> None:
        with TemporaryDirectory() as directory:
            target = Path(directory) / "target"
            target.mkdir()
            sentinel = target / "sentinel.txt"
            sentinel.write_bytes(b"preserve")
            output = Path(directory) / "assessment-output"
            output.symlink_to(target, target_is_directory=True)

            with self.assertRaisesRegex(OSError, "must not be a link or junction"):
                _atomic_commit(output, (_artifact("assessment.json", b"new"),))

            self.assertTrue(output.is_symlink())
            self.assertEqual(sentinel.read_bytes(), b"preserve")
            self.assertFalse((target / "assessment.json").exists())

    @unittest.skipIf(os.name == "nt", "directory fsync is not available on Windows")
    def test_staging_syncs_each_file_and_directory(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            real_fsync = transaction.os.fsync
            calls: list[int] = []

            def record_fsync(descriptor: int) -> None:
                calls.append(descriptor)
                real_fsync(descriptor)

            with mock.patch.object(transaction.os, "fsync", record_fsync):
                _atomic_commit(
                    output,
                    (
                        _artifact("assessment.json", b"one"),
                        _artifact("nested/two", b"two"),
                    ),
                )
            self.assertGreaterEqual(len(calls), 2)

    def test_two_process_publishers_never_interleave_generations(self) -> None:
        context = multiprocessing.get_context("spawn")
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            first_entered = context.Event()
            first_release = context.Event()
            second_entered = context.Event()
            second_release = context.Event()
            first = context.Process(
                target=_process_publish,
                args=(str(output), "first", first_entered, first_release),
            )
            second = context.Process(
                target=_process_publish,
                args=(str(output), "second", second_entered, second_release),
            )
            try:
                first.start()
                self.assertTrue(first_entered.wait(10))
                second.start()
                self.assertFalse(second_entered.wait(0.2))
                first_release.set()
                self.assertTrue(second_entered.wait(10))
                second_release.set()
                first.join(10)
                second.join(10)
            finally:
                first_release.set()
                second_release.set()
                if first.is_alive():
                    first.terminate()
                if second.is_alive():
                    second.terminate()
                first.join()
                second.join()

            self.assertEqual(first.exitcode, 0)
            self.assertEqual(second.exitcode, 0)
            self.assertEqual(
                _snapshot(output),
                {
                    "assessment.json": b"second",
                    "assessment.manifest.json": b"manifest-second",
                },
            )
            self.assertEqual(_transactions(output), ())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
