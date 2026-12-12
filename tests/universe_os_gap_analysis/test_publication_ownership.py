"""Ownership boundary for destructive whole-generation output replacement."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.universe_os_gap_analysis import publication_ownership as ownership
from tools.universe_os_gap_analysis import publish_transaction as transaction
from tools.universe_os_gap_analysis.model_builder import RenderedArtifact
from tools.universe_os_gap_analysis.pipeline import PipelineConfig


def _artifact(content: bytes) -> RenderedArtifact:
    return RenderedArtifact(name="assessment.json", content=content)


def _assert_owned(test: unittest.TestCase, output: Path) -> None:
    test.assertEqual(
        (output / ownership.OUTPUT_OWNER_MARKER).read_bytes(),
        ownership.ownership_artifact(output.resolve()).content,
    )


class PublicationOwnershipTests(unittest.TestCase):
    def test_pipeline_rejects_repository_and_ancestor_outputs(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()

            for output in (repo, root):
                with self.subTest(output=output), self.assertRaisesRegex(
                    ValueError, "repository root or an ancestor"
                ):
                    PipelineConfig(repo_root=repo, output_dir=output)

    def test_missing_and_empty_outputs_are_initialized_as_managed(self) -> None:
        for precreate in (False, True):
            with self.subTest(precreate=precreate), TemporaryDirectory() as directory:
                output = Path(directory) / "assessment-output"
                if precreate:
                    output.mkdir()

                written = transaction._atomic_commit(output, (_artifact(b"first"),))

                self.assertEqual((output / "assessment.json").read_bytes(), b"first")
                _assert_owned(self, output)
                self.assertEqual(written, (str(output / "assessment.json"),))

    def test_unowned_nonempty_output_is_never_replaced(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "shared-output"
            output.mkdir()
            sentinel = output / "keep.txt"
            sentinel.write_bytes(b"user data")

            with self.assertRaisesRegex(OSError, "without its valid"):
                transaction._atomic_commit(output, (_artifact(b"new"),))

            self.assertEqual(sentinel.read_bytes(), b"user data")
            self.assertEqual(tuple(output.iterdir()), (sentinel,))
            self.assertFalse(transaction.publication_workspace(output).exists())

    def test_owned_second_generation_removes_stale_files_but_keeps_marker(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            transaction._atomic_commit(output, (_artifact(b"old"),))
            (output / "stale.txt").write_bytes(b"stale")

            written = transaction._atomic_commit(output, (_artifact(b"new"),))

            self.assertEqual((output / "assessment.json").read_bytes(), b"new")
            self.assertFalse((output / "stale.txt").exists())
            _assert_owned(self, output)
            self.assertNotIn(ownership.OUTPUT_OWNER_MARKER, written)

    def test_tampered_or_misrouted_owner_marker_fails_closed(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "assessment-output"
            transaction._atomic_commit(output, (_artifact(b"old"),))
            marker = output / ownership.OUTPUT_OWNER_MARKER
            marker.write_bytes(
                ownership.ownership_artifact(root / "different-output").content
            )

            with self.assertRaisesRegex(OSError, "invalid ownership marker"):
                transaction._atomic_commit(output, (_artifact(b"new"),))

            self.assertEqual((output / "assessment.json").read_bytes(), b"old")
            self.assertNotEqual(
                marker.read_bytes(), ownership.ownership_artifact(output).content
            )

    def test_marker_name_cannot_be_claimed_as_a_formal_artifact(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            marker = RenderedArtifact(
                name=ownership.OUTPUT_OWNER_MARKER,
                content=b"not an ownership marker",
            )

            with self.assertRaisesRegex(ValueError, "duplicate artifact name"):
                transaction._atomic_commit(output, (marker,))

            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
