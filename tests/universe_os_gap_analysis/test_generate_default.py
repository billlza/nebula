"""CLI contracts for the repository-relative durable generation default."""

from __future__ import annotations

import dataclasses
import io
import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from tools.universe_os_gap_analysis import generate as generate_module
from tools.universe_os_gap_analysis import pipeline
from tools.universe_os_gap_analysis.generate import DEFAULT_OUTPUT_DIR
from tools.universe_os_gap_analysis.pipeline import (
    EXIT_OK,
    PipelineConfig,
    PipelineResult,
)
from tools.universe_os_gap_analysis.publication_workspace import publication_workspace
from tools.universe_os_gap_analysis.publication_ownership import OUTPUT_OWNER_MARKER

from .test_pipeline_revision_barrier import (
    _artifact,
    _git,
    _stub_analytic_stages,
    _temporary_repository,
)
from .test_validator import build_valid_model


def _minimal_pipeline(config: PipelineConfig) -> PipelineResult:
    isolated = dataclasses.replace(
        config,
        evaluators=(),
        renderers=(_artifact,),
        manifest_builder=None,
    )
    return pipeline.run_pipeline(
        isolated, assembler=lambda _context: build_valid_model()
    )


class DefaultGenerateOutputTests(unittest.TestCase):
    def test_default_cli_publishes_atomically_without_touching_tracked_snapshot(
        self,
    ) -> None:
        with _temporary_repository() as (_root, repo):
            tracked_snapshot = (
                repo
                / "tools"
                / "universe_os_gap_analysis"
                / "artifacts"
                / "assessment.json"
            )
            tracked_snapshot.parent.mkdir(parents=True)
            tracked_snapshot.write_bytes(b"frozen tracked snapshot")
            _git(repo, "add", tracked_snapshot.relative_to(repo).as_posix())
            _git(repo, "commit", "--quiet", "-m", "tracked snapshot")

            output = repo / DEFAULT_OUTPUT_DIR
            output.mkdir()
            stdout = io.StringIO()
            with (
                _stub_analytic_stages(),
                mock.patch.object(
                    generate_module, "run_pipeline", side_effect=_minimal_pipeline
                ),
                redirect_stdout(stdout),
            ):
                exit_code = generate_module.main(("--repo-root", str(repo)))

            summary = json.loads(stdout.getvalue())
            self.assertEqual(exit_code, EXIT_OK)
            self.assertTrue(summary["published"])
            self.assertIsNone(summary["errorCode"])
            self.assertEqual(summary["outputDirectory"], str(output.resolve()))
            self.assertEqual(
                {path.name for path in output.iterdir()},
                {"assessment.json", OUTPUT_OWNER_MARKER},
            )
            self.assertEqual(
                tracked_snapshot.read_bytes(), b"frozen tracked snapshot"
            )
            tracked_default = subprocess.run(
                ("git", "ls-files", "--", DEFAULT_OUTPUT_DIR.as_posix()),
                cwd=repo,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True,
            )
            self.assertEqual(tracked_default.stdout, b"")

            workspace = publication_workspace(output)
            self.assertTrue(workspace.is_dir())
            self.assertFalse(any(path.is_dir() for path in workspace.iterdir()))

    def test_explicit_output_directory_keeps_caller_selected_path(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            explicit = root / "caller-output"
            result = PipelineResult(
                exit_code=EXIT_OK,
                published=False,
                dry_run=True,
                stages=(),
            )
            stdout = io.StringIO()
            with (
                mock.patch.object(
                    generate_module,
                    "generate_assessment",
                    return_value=result,
                ) as generate,
                redirect_stdout(stdout),
            ):
                exit_code = generate_module.main(
                    (
                        "--repo-root",
                        str(repo),
                        "--output-dir",
                        str(explicit),
                        "--dry-run",
                    )
                )

            self.assertEqual(exit_code, EXIT_OK)
            generate.assert_called_once_with(
                repo.resolve(), explicit.resolve(), dry_run=True
            )
            self.assertEqual(
                json.loads(stdout.getvalue())["outputDirectory"],
                str(explicit.resolve()),
            )

    def test_output_cannot_be_a_repository_ancestor(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            stderr = io.StringIO()
            with (
                mock.patch.object(generate_module, "run_pipeline") as run_pipeline,
                redirect_stderr(stderr),
                self.assertRaises(SystemExit) as captured,
            ):
                generate_module.main(
                    ("--repo-root", str(repo), "--output-dir", str(root))
                )

            self.assertEqual(captured.exception.code, 2)
            self.assertIn("repository root or an ancestor", stderr.getvalue())
            run_pipeline.assert_not_called()


if __name__ == "__main__":
    unittest.main()
