"""Failure, recovery, and concurrency contracts for artifact publication."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from tools.universe_os_gap_analysis import publish_transaction as transaction
from tools.universe_os_gap_analysis.model_builder import (
    RenderedArtifact,
    _atomic_commit,
)


def _artifact(name: str, content: bytes) -> RenderedArtifact:
    return RenderedArtifact(name=name, content=content)


def _snapshot(directory: Path) -> dict[str, bytes]:
    if not directory.exists():
        return {}
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file() and path.name != ".universe-os-assessment-owner"
    }


def _transactions(output: Path) -> tuple[Path, ...]:
    workspace = transaction.publication_workspace(output)
    if not workspace.exists():
        return ()
    prefixes = tuple(
        transaction._transaction_prefix(state)
        for state in ("building", "pending", "committed")
    )
    return tuple(
        path for path in workspace.iterdir() if path.name.startswith(prefixes)
    )
class PublishTransactionTests(unittest.TestCase):
    def test_success_replaces_the_complete_set_and_removes_stale_files(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            _atomic_commit(
                output,
                (
                    _artifact("assessment.json", b"old"),
                    _artifact("stale.csv", b"stale"),
                ),
            )

            written = _atomic_commit(
                output,
                (
                    _artifact("assessment.json", b"new"),
                    _artifact("nested/matrix.csv", b"matrix"),
                    _artifact("assessment.manifest.json", b"manifest"),
                ),
            )

            self.assertEqual(
                _snapshot(output),
                {
                    "assessment.json": b"new",
                    "assessment.manifest.json": b"manifest",
                    "nested/matrix.csv": b"matrix",
                },
            )
            self.assertEqual(
                written,
                tuple(
                    sorted(
                        str(output / name)
                        for name in (
                            "assessment.json",
                            "nested/matrix.csv",
                            "assessment.manifest.json",
                        )
                    )
                ),
            )
            self.assertEqual(_transactions(output), ())

    def test_pre_commit_check_observes_staged_set_before_old_output_moves(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            _atomic_commit(output, (_artifact("assessment.json", b"old"),))
            sentinel = RuntimeError("revision changed before commit")

            def reject() -> None:
                self.assertEqual(_snapshot(output), {"assessment.json": b"old"})
                pending = _transactions(output)
                self.assertEqual(len(pending), 1)
                self.assertEqual(
                    _snapshot(pending[0] / "new"),
                    {"assessment.json": b"new", "matrix.csv": b"matrix"},
                )
                raise sentinel

            with self.assertRaises(RuntimeError) as captured:
                _atomic_commit(
                    output,
                    (
                        _artifact("assessment.json", b"new"),
                        _artifact("matrix.csv", b"matrix"),
                    ),
                    pre_commit_check=reject,
                )

            self.assertIs(captured.exception, sentinel)
            self.assertEqual(_snapshot(output), {"assessment.json": b"old"})
            self.assertEqual(_transactions(output), ())

    def test_staging_failure_never_moves_the_old_generation(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            _atomic_commit(output, (_artifact("assessment.json", b"old"),))

            def fail_staging(pending: Path, _artifacts: object) -> None:
                (pending / "new").mkdir()
                (pending / "new" / "partial").write_bytes(b"partial")
                raise OSError("injected staging failure")

            with mock.patch.object(transaction, "_stage_generation", fail_staging):
                with self.assertRaisesRegex(OSError, "injected staging failure"):
                    _atomic_commit(output, (_artifact("assessment.json", b"new"),))

            self.assertEqual(_snapshot(output), {"assessment.json": b"old"})
            self.assertEqual(_transactions(output), ())

    def test_incomplete_building_state_is_cleaned_without_moving_old_output(
        self,
    ) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            _atomic_commit(output, (_artifact("assessment.json", b"old"),))
            destination = output.resolve(strict=False)
            building = Path(
                transaction.tempfile.mkdtemp(
                    prefix=transaction._transaction_prefix("building"),
                    dir=transaction.publication_workspace(destination),
                )
            )
            (building / "partial").write_bytes(b"incomplete")

            _atomic_commit(output, (_artifact("assessment.json", b"new"),))

            self.assertEqual(_snapshot(output), {"assessment.json": b"new"})
            self.assertEqual(_transactions(output), ())

    def test_every_swap_failure_restores_the_old_set(self) -> None:
        failure_points = (
            "move-old-before",
            "move-old-after",
            "install-new-before",
            "install-new-after",
            "mark-committed-before",
            "mark-committed-after",
        )
        for failure_point in failure_points:
            with (
                self.subTest(failure_point=failure_point),
                TemporaryDirectory() as directory,
            ):
                output = Path(directory) / "assessment-output"
                _atomic_commit(
                    output,
                    (
                        _artifact("assessment.json", b"old"),
                        _artifact("old-only", b"old"),
                    ),
                )
                real_replace = transaction._replace_and_sync
                injected = False

                def fail_once(source: Path, destination: Path) -> None:
                    nonlocal injected
                    move_old = (
                        source == output.resolve() and destination.name == "old"
                    )
                    install_new = (
                        source.name == "new" and destination == output.resolve()
                    )
                    mark_committed = (
                        source.name.startswith("pending-")
                        and destination.name.startswith("committed-")
                    )
                    operation = failure_point.rsplit("-", 1)[0]
                    should_fail = {
                        "move-old": move_old,
                        "install-new": install_new,
                        "mark-committed": mark_committed,
                    }[operation]
                    if should_fail and not injected:
                        injected = True
                        if failure_point.endswith("-after"):
                            real_replace(source, destination)
                        raise OSError(f"injected {failure_point} failure")
                    real_replace(source, destination)

                with mock.patch.object(transaction, "_replace_and_sync", fail_once):
                    with self.assertRaisesRegex(
                        OSError, f"injected {failure_point} failure"
                    ):
                        _atomic_commit(
                            output,
                            (
                                _artifact("assessment.json", b"new"),
                                _artifact("new-only", b"new"),
                            ),
                        )

                self.assertEqual(
                    _snapshot(output),
                    {"assessment.json": b"old", "old-only": b"old"},
                )
                self.assertEqual(_transactions(output), ())

if __name__ == "__main__":  # pragma: no cover
    unittest.main()
