"""Execution-policy and atomic-publish cases loaded by the E2E suite."""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.universe_os_gap_analysis import cli, pipeline
from tools.universe_os_gap_analysis.json_renderer import ASSESSMENT_JSON_ARTIFACT_NAME
from tools.universe_os_gap_analysis.model_builder import RenderedArtifact
from tools.universe_os_gap_analysis.models import AssessmentModel
from tools.universe_os_gap_analysis.pipeline import (
    EXIT_OK,
    EXIT_RENDER_PARITY_FAILED,
    EXIT_VALIDATION_FAILED,
    PipelineConfig,
)

from .test_e2e_integration import (
    _model_missing_record,
    _no_staging_left,
    _real_repo_root,
    _run_stable,
    _static_assembler,
)
from .test_validator import build_valid_model


class DefaultExecutionPolicyTests(unittest.TestCase):
    """The default policy disables network and external command execution."""

    def test_pipeline_module_disables_network_and_commands(self) -> None:
        self.assertFalse(pipeline.NETWORK_ENABLED)
        self.assertFalse(pipeline.EXTERNAL_COMMANDS_ENABLED)

    def test_default_config_policy_is_disabled_with_no_allowlist(self) -> None:
        config = PipelineConfig(
            repo_root=_real_repo_root(), output_dir=Path("/nonexistent-output")
        )
        self.assertFalse(config.execution_policy.enabled)
        self.assertEqual(config.execution_policy.commands, ())

    def test_cli_summary_reports_read_only_policy(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                cli.main(
                    [
                        "--repo-root",
                        str(_real_repo_root()),
                        "--output-dir",
                        str(output),
                        "--dry-run",
                    ]
                )
            payload = json.loads(stdout.getvalue())
            self.assertFalse(payload["networkEnabled"])
            self.assertFalse(payload["externalCommandsEnabled"])
            self.assertEqual(payload["writtenPaths"], [])


class AtomicPublishTests(unittest.TestCase):
    """A failed transaction preserves an existing valid assessment."""

    def test_failed_publish_preserves_prior_assessment(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            output.mkdir(parents=True)
            prior = output / ASSESSMENT_JSON_ARTIFACT_NAME
            prior_bytes = b'{"prior": "assessment"}'
            prior.write_bytes(prior_bytes)

            config = PipelineConfig(
                repo_root=_real_repo_root(), output_dir=output, dry_run=False
            )
            result = _run_stable(
                config, assembler=_static_assembler(_model_missing_record())
            )
            self.assertEqual(result.exit_code, EXIT_VALIDATION_FAILED)
            self.assertFalse(result.published)
            self.assertEqual(result.written_paths, ())
            self.assertEqual(prior.read_bytes(), prior_bytes)
            self.assertTrue(_no_staging_left(output))

    def test_failed_render_preserves_prior_assessment(self) -> None:
        def boom(_model: AssessmentModel) -> RenderedArtifact:
            raise RuntimeError("renderer blew up")

        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            output.mkdir(parents=True)
            prior = output / ASSESSMENT_JSON_ARTIFACT_NAME
            prior_bytes = b'{"prior": "assessment"}'
            prior.write_bytes(prior_bytes)
            config = PipelineConfig(
                repo_root=_real_repo_root(),
                output_dir=output,
                dry_run=False,
                renderers=(boom,),
            )
            result = _run_stable(
                config, assembler=_static_assembler(build_valid_model())
            )
            self.assertEqual(result.exit_code, EXIT_RENDER_PARITY_FAILED)
            self.assertFalse(result.published)
            self.assertEqual(result.written_paths, ())
            self.assertEqual(prior.read_bytes(), prior_bytes)
            self.assertTrue(_no_staging_left(output))

    def test_successful_publish_leaves_no_staging_directory(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "assessment-output"
            config = PipelineConfig(
                repo_root=_real_repo_root(), output_dir=output, dry_run=False
            )
            result = _run_stable(
                config, assembler=_static_assembler(build_valid_model())
            )
            self.assertEqual(result.exit_code, EXIT_OK, msg=result.findings)
            self.assertTrue(result.published)
            self.assertTrue(_no_staging_left(output))
