"""Final source-identity checks at the assessment publication boundary."""

from __future__ import annotations

import os
import subprocess
import unittest
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Callable, Iterator
from unittest import mock

from tools.universe_os_gap_analysis import pipeline
from tools.universe_os_gap_analysis.model_builder import RenderedArtifact
from tools.universe_os_gap_analysis.publication_ownership import OUTPUT_OWNER_MARKER
from tools.universe_os_gap_analysis.publish_transaction import _atomic_commit
from tools.universe_os_gap_analysis.models import AssessmentModel, AssessmentRevision
from tools.universe_os_gap_analysis.pipeline import (
    EXIT_OK,
    EXIT_REPOSITORY_DRIFT,
    PipelineConfig,
    PipelineContext,
    STAGE_PUBLISH,
    run_pipeline,
)
from tools.universe_os_gap_analysis.pipeline_revision import SOURCE_IDENTITY_FIELDS
from tools.universe_os_gap_analysis.publication_workspace import publication_workspace
from tools.universe_os_gap_analysis.revision import RevisionBinder, RevisionBindingError

from .test_validator import build_valid_model


def _git(repo: Path, *arguments: str) -> None:
    subprocess.run(
        ("git", *arguments),
        cwd=repo,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )


@contextmanager
def _temporary_repository() -> Iterator[tuple[Path, Path]]:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        repo = root / "repo"
        repo.mkdir()
        _git(repo, "init", "--quiet")
        _git(repo, "config", "user.email", "tests@example.invalid")
        _git(repo, "config", "user.name", "UniverseOS Tests")
        _git(repo, "config", "core.filemode", "true")
        (repo / "VERSION").write_text("1.0.0\n", encoding="utf-8")
        (repo / "tracked.txt").write_text("original\n", encoding="utf-8")
        _git(repo, "add", "VERSION", "tracked.txt")
        _git(repo, "commit", "--quiet", "-m", "initial")
        yield root, repo


@contextmanager
def _stub_analytic_stages() -> Iterator[None]:
    evidence = SimpleNamespace(records=())
    with ExitStack() as stack:
        stack.enter_context(
            mock.patch.object(pipeline, "discover_source_inventory", return_value=())
        )
        stack.enter_context(
            mock.patch.object(
                pipeline,
                "adapt_repository_evidence",
                return_value=SimpleNamespace(),
            )
        )
        stack.enter_context(
            mock.patch.object(pipeline, "collect_evidence", return_value=evidence)
        )
        stack.enter_context(
            mock.patch.object(pipeline, "detect_evidence_conflicts", return_value=())
        )
        stack.enter_context(
            mock.patch.object(
                pipeline,
                "guard_evidence",
                return_value=SimpleNamespace(),
            )
        )
        yield


def _artifact(_model: AssessmentModel) -> RenderedArtifact:
    return RenderedArtifact(name="assessment.json", content=b"{}")


def _config(
    repo: Path,
    output: Path,
    renderer: Callable[[AssessmentModel], RenderedArtifact] = _artifact,
    *,
    dry_run: bool = False,
) -> PipelineConfig:
    return PipelineConfig(
        repo_root=repo,
        output_dir=output,
        dry_run=dry_run,
        renderers=(renderer,),
        evaluators=(),
        manifest_builder=None,
    )


def _run(
    config: PipelineConfig,
    assembler: Callable[[PipelineContext], AssessmentModel],
):
    with _stub_analytic_stages():
        return run_pipeline(config, assembler=assembler)


class RevisionIdentityContractTests(unittest.TestCase):
    def test_source_identity_is_explicit_and_excludes_only_the_timestamp(self) -> None:
        self.assertEqual(
            SOURCE_IDENTITY_FIELDS,
            (
                "commit_id",
                "branch",
                "version",
                "describe",
                "tags",
                "repository_root_id",
                "worktree_clean",
                "fingerprint_algorithm",
                "worktree_fingerprint",
                "tracked_diff_hash",
                "untracked_path_set_hash",
                "excluded_paths",
            ),
        )

    def test_stable_dry_run_binds_twice_and_writes_nothing(self) -> None:
        with _temporary_repository() as (root, repo):
            output = repo / "artifacts"
            calls: list[tuple[Path, tuple[Path, ...]]] = []
            bindings: list[AssessmentRevision] = []

            class RecordingBinder:
                def bind(
                    self, bound_root: Path, exclusions: tuple[Path, ...]
                ) -> AssessmentRevision:
                    calls.append((bound_root, tuple(exclusions)))
                    revision = RevisionBinder().bind(bound_root, exclusions)
                    bindings.append(revision)
                    return revision

            with mock.patch.object(pipeline, "RevisionBinder", RecordingBinder):
                result = _run(
                    _config(repo, output, dry_run=True),
                    lambda _context: build_valid_model(),
                )

            self.assertEqual(result.exit_code, EXIT_OK, msg=result.detail)
            self.assertFalse(result.published)
            self.assertEqual(result.written_paths, ())
            self.assertFalse(output.exists())
            expected = (output, publication_workspace(output))
            self.assertEqual(calls, [(repo, expected), (repo, expected)])
            self.assertNotEqual(
                bindings[0].assessed_at_utc,
                bindings[1].assessed_at_utc,
            )

    def test_stable_in_repository_publish_ignores_only_its_exact_workspace(self) -> None:
        with _temporary_repository() as (_root, repo):
            output = repo / "artifacts"
            result = _run(
                _config(repo, output), lambda _context: build_valid_model()
            )

            self.assertEqual(result.exit_code, EXIT_OK, msg=result.detail)
            self.assertTrue(result.published)
            self.assertEqual((output / "assessment.json").read_bytes(), b"{}")


class FinalRevisionBarrierTests(unittest.TestCase):
    def _assert_drift(
        self,
        *,
        mutation: Callable[[Path], None],
        phase: str,
        changed_field: str,
    ) -> None:
        with _temporary_repository() as (root, repo):
            output = root / "prior-output"
            prior = output / "prior.txt"
            _atomic_commit(
                output,
                (RenderedArtifact(name="prior.txt", content=b"prior generation"),),
            )

            def assembler(_context: PipelineContext) -> AssessmentModel:
                if phase == "assembly":
                    mutation(repo)
                return build_valid_model()

            def renderer(model: AssessmentModel) -> RenderedArtifact:
                if phase == "render":
                    mutation(repo)
                return _artifact(model)

            result = _run(_config(repo, output, renderer), assembler)

            self.assertEqual(result.exit_code, EXIT_REPOSITORY_DRIFT)
            self.assertEqual(result.error_code, "REV-DRIFT")
            self.assertIn(changed_field, result.detail)
            self.assertFalse(result.published)
            self.assertEqual(result.written_paths, ())
            self.assertIsNone(result.publish_result)
            self.assertEqual(result.stages[-1].name, STAGE_PUBLISH)
            self.assertEqual(result.stages[-1].status, "failed")
            self.assertEqual(result.stages[-1].error_code, "REV-DRIFT")
            self.assertEqual(prior.read_bytes(), b"prior generation")
            self.assertEqual(
                {path.name for path in output.iterdir()},
                {"prior.txt", OUTPUT_OWNER_MARKER},
            )

    def test_tracked_content_change_during_assembly_fails_closed(self) -> None:
        self._assert_drift(
            mutation=lambda repo: (repo / "tracked.txt").write_text(
                "changed\n", encoding="utf-8"
            ),
            phase="assembly",
            changed_field="tracked_diff_hash",
        )

    def test_untracked_path_change_during_render_fails_closed(self) -> None:
        self._assert_drift(
            mutation=lambda repo: (repo / "new.txt").write_text(
                "new\n", encoding="utf-8"
            ),
            phase="render",
            changed_field="untracked_path_set_hash",
        )

    @unittest.skipUnless(os.name == "posix", "POSIX executable modes are required")
    def test_mode_change_during_render_fails_closed(self) -> None:
        self._assert_drift(
            mutation=lambda repo: os.chmod(repo / "tracked.txt", 0o755),
            phase="render",
            changed_field="worktree_fingerprint",
        )

    def test_version_change_during_assembly_fails_closed(self) -> None:
        self._assert_drift(
            mutation=lambda repo: (repo / "VERSION").write_text(
                "2.0.0\n", encoding="utf-8"
            ),
            phase="assembly",
            changed_field="version",
        )

    def test_final_rebind_error_is_observable_and_preserves_prior_output(self) -> None:
        with _temporary_repository() as (root, repo):
            output = root / "prior-output"
            prior = output / "prior.txt"
            _atomic_commit(
                output,
                (RenderedArtifact(name="prior.txt", content=b"prior generation"),),
            )
            initial = RevisionBinder().bind(
                repo, (output, publication_workspace(output))
            )
            failure = RevisionBindingError(
                "REV-GIT-COMMAND",
                "final repository state could not be read",
                operation="git-status",
            )

            with mock.patch.object(
                pipeline.RevisionBinder,
                "bind",
                side_effect=(initial, failure),
            ):
                result = _run(
                    _config(repo, output),
                    lambda _context: build_valid_model(),
                )

            self.assertEqual(result.exit_code, EXIT_REPOSITORY_DRIFT)
            self.assertEqual(result.error_code, "REV-GIT-COMMAND")
            self.assertIn("final repository state could not be read", result.detail)
            self.assertFalse(result.published)
            self.assertEqual(result.written_paths, ())
            self.assertEqual(result.stages[-1].error_code, "REV-GIT-COMMAND")
            self.assertEqual(prior.read_bytes(), b"prior generation")
            self.assertEqual(
                {path.name for path in output.iterdir()},
                {"prior.txt", OUTPUT_OWNER_MARKER},
            )


if __name__ == "__main__":
    unittest.main()
