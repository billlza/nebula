"""Compatibility and fail-closed tests for the split execution facade."""

from __future__ import annotations

import os
import pickle
import tempfile
import typing
import unittest
from pathlib import Path
from unittest.mock import patch

import tools.universe_os_gap_analysis as package
from tests.universe_os_gap_analysis.test_execution import _command, _repository
from tools.universe_os_gap_analysis import execution as facade
from tools.universe_os_gap_analysis import (
    execution_artifacts,
    execution_models,
    execution_runner,
)
from tools.universe_os_gap_analysis.identifiers import StableId
from tools.universe_os_gap_analysis.models import ExecutionState
from tools.universe_os_gap_analysis.revision import RevisionBindingError

_MODEL_NAMES = (
    "AllowlistedCommand",
    "EnvironmentSummary",
    "ExecutionArtifactReference",
    "ExecutionEvidence",
    "ExecutionOutcome",
    "ExecutionPolicy",
    "ExecutionRevisionSnapshot",
    "ExecutionSnapshotProvider",
    "ExecutionValidationState",
    "PlatformSummary",
    "RevisionExecutionSnapshotProvider",
)


class ExecutionFacadeCompatibilityTests(unittest.TestCase):
    def test_package_facade_and_internal_modules_share_public_objects(self) -> None:
        for name in _MODEL_NAMES:
            with self.subTest(name=name):
                public_value = getattr(facade, name)
                self.assertIs(getattr(package, name), public_value)
                self.assertIs(getattr(execution_models, name), public_value)
                self.assertEqual(
                    public_value.__module__,
                    "tools.universe_os_gap_analysis.execution",
                )
        self.assertIs(package.LocalExecutionRunner, facade.LocalExecutionRunner)
        self.assertIs(
            execution_runner.LocalExecutionRunner,
            facade.LocalExecutionRunner,
        )
        self.assertEqual(
            facade.LocalExecutionRunner.__module__,
            "tools.universe_os_gap_analysis.execution",
        )
        self.assertIs(package.execute_local_command, facade.execute_local_command)

    def test_models_provider_and_runner_keep_the_historical_pickle_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command = _command("TST-pickle", "print('pickle')")
            values = (
                facade.ExecutionOutcome.SUCCEEDED,
                facade.ExecutionPolicy(enabled=True, commands=(command,)),
                facade.RevisionExecutionSnapshotProvider(),
                facade.LocalExecutionRunner(root, root / "artifacts"),
            )
            for value in values:
                with self.subTest(type=type(value).__name__):
                    payload = pickle.dumps(value)
                    restored = pickle.loads(payload)
                    self.assertIs(type(restored), type(value))
                    self.assertNotIn(b"execution_models", payload)
                    self.assertNotIn(b"execution_runner", payload)
                    self.assertIn(b"execution", payload)

    def test_runtime_type_hints_resolve_through_the_historical_module(self) -> None:
        policy_hints = typing.get_type_hints(facade.ExecutionPolicy)
        evidence_hints = typing.get_type_hints(facade.ExecutionEvidence)

        self.assertEqual(
            policy_hints["commands"],
            tuple[facade.AllowlistedCommand, ...],
        )
        self.assertIs(evidence_hints["id"], facade.StableId)
        self.assertIs(evidence_hints["execution_state"], ExecutionState)

    def test_public_methods_keep_historical_identity_and_pickle_resolution(self) -> None:
        methods = (
            facade.AllowlistedCommand.redacted_command,
            facade.ExecutionPolicy.command,
            facade.RevisionExecutionSnapshotProvider.capture,
            facade.LocalExecutionRunner.execute,
        )
        for method in methods:
            with self.subTest(method=method.__qualname__):
                self.assertEqual(
                    method.__module__,
                    "tools.universe_os_gap_analysis.execution",
                )
                payload = pickle.dumps(method)
                self.assertIs(pickle.loads(payload), method)
                self.assertNotIn(b"execution_models", payload)
                self.assertNotIn(b"execution_runner", payload)

    def test_function_and_runner_facades_produce_equal_picklable_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _repository(root)
            output = root / "artifacts"
            command = _command("TST-equivalent", "print('same-output')")
            policy = facade.ExecutionPolicy(enabled=True, commands=(command,))

            class_result = facade.LocalExecutionRunner(root, output).execute(
                policy, command.command_id
            )
            function_result = facade.execute_local_command(
                root, output, policy, command.command_id
            )

        self.assertEqual(class_result, function_result)
        self.assertTrue(class_result.gate_pass)
        payload = pickle.dumps(class_result)
        self.assertEqual(pickle.loads(payload), class_result)
        self.assertNotIn(b"execution_models", payload)


class _InvalidSnapshotProvider:
    def capture(
        self, _repo_root: Path, _assessment_output_paths: tuple[Path, ...]
    ) -> object:
        return object()


class _BindingFailureProvider:
    def capture(
        self, _repo_root: Path, _assessment_output_paths: tuple[Path, ...]
    ) -> object:
        raise RevisionBindingError(
            "REV-SNAPSHOT",
            "fixture binding failed",
            operation="capture-execution-snapshot",
        )


class _StableSnapshotProvider:
    _snapshot = facade.ExecutionRevisionSnapshot(
        commit_id="a" * 40,
        branch="fixture",
        version="1.0.0",
        repository_root_id=StableId("repository-fixture"),
        fingerprint_algorithm="fixture-sha256",
        worktree_fingerprint="b" * 64,
        tracked_diff_hash="c" * 64,
        untracked_path_set_hash="d" * 64,
    )

    def capture(
        self, _repo_root: Path, _assessment_output_paths: tuple[Path, ...]
    ) -> facade.ExecutionRevisionSnapshot:
        return self._snapshot


class ExecutionFacadeFailureTests(unittest.TestCase):
    def test_invalid_snapshot_fails_before_process_creation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / "must-not-exist"
            command = _command(
                "TST-invalid-snapshot",
                f"from pathlib import Path; Path({str(marker)!r}).touch()",
            )
            runner = facade.LocalExecutionRunner(
                root,
                root / "artifacts",
                snapshot_provider=_InvalidSnapshotProvider(),
            )
            evidence = runner.execute(
                facade.ExecutionPolicy(enabled=True, commands=(command,)),
                command.command_id,
            )

        self.assertIs(evidence.outcome, facade.ExecutionOutcome.SNAPSHOT_FAILED)
        self.assertIs(evidence.execution_state, ExecutionState.FAILED)
        self.assertIs(
            evidence.validation_state,
            facade.ExecutionValidationState.INVALIDATED,
        )
        self.assertEqual(
            evidence.detail,
            "execution snapshot failed: snapshot provider returned an invalid model",
        )
        self.assertIsNone(evidence.stdout_artifact)
        self.assertFalse(evidence.gate_pass)
        self.assertFalse(marker.exists())

    def test_revision_binding_error_code_is_retained_in_failed_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command = _command("TST-binding-error", "raise SystemExit('must not run')")
            evidence = facade.LocalExecutionRunner(
                root,
                root / "artifacts",
                snapshot_provider=_BindingFailureProvider(),
            ).execute(
                facade.ExecutionPolicy(enabled=True, commands=(command,)),
                command.command_id,
            )

        self.assertIs(evidence.outcome, facade.ExecutionOutcome.SNAPSHOT_FAILED)
        self.assertEqual(evidence.detail, "REV-SNAPSHOT: fixture binding failed")
        self.assertIsNone(evidence.before_revision)
        self.assertFalse(evidence.gate_pass)

    def test_artifact_persistence_failure_never_reports_process_success(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _repository(root)
            output = root / "artifacts"
            output.mkdir()
            blocker = output / "executions"
            blocker.write_text("not a directory", encoding="utf-8")
            command = _command("TST-artifact-failure", "print('captured')")
            evidence = facade.LocalExecutionRunner(root, output).execute(
                facade.ExecutionPolicy(enabled=True, commands=(command,)),
                command.command_id,
            )

            self.assertEqual(blocker.read_text(encoding="utf-8"), "not a directory")
            self.assertEqual(list(output.glob(".*.tmp")), [])

        self.assertIs(evidence.outcome, facade.ExecutionOutcome.ARTIFACT_FAILED)
        self.assertEqual(evidence.exit_status, 0)
        self.assertIs(evidence.execution_state, ExecutionState.FAILED)
        self.assertIs(
            evidence.validation_state,
            facade.ExecutionValidationState.INVALIDATED,
        )
        self.assertTrue(
            evidence.detail.startswith("execution artifacts could not be persisted:")
        )
        self.assertIsNone(evidence.stdout_artifact)
        self.assertIsNone(evidence.stderr_artifact)
        self.assertFalse(evidence.gate_pass)

    @unittest.skipUnless(os.name == "posix", "descriptor-relative path semantics required")
    def test_artifact_writer_rejects_a_replaced_output_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            _repository(root)
            output = root / "artifacts"
            command = _command(
                "TST-artifact-root-symlink",
                (
                    "from pathlib import Path; "
                    f"Path({str(output)!r}).symlink_to("
                    f"Path({outside!r}), target_is_directory=True); "
                    "print('captured')"
                ),
            )
            evidence = facade.LocalExecutionRunner(
                root,
                output,
                snapshot_provider=_StableSnapshotProvider(),
            ).execute(
                facade.ExecutionPolicy(enabled=True, commands=(command,)),
                command.command_id,
            )

            self.assertTrue(output.is_symlink())
            self.assertEqual(list(Path(outside).iterdir()), [])

        self.assertIs(evidence.outcome, facade.ExecutionOutcome.ARTIFACT_FAILED)
        self.assertIsNone(evidence.stdout_artifact)
        self.assertIsNone(evidence.stderr_artifact)
        self.assertFalse(evidence.gate_pass)

    @unittest.skipUnless(os.name == "posix", "descriptor-relative path semantics required")
    def test_directory_identity_drift_fails_and_removes_owned_temporary(self) -> None:
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            _repository(root)
            parent = root / "artifact-parent"
            parent.mkdir()
            detached = root / "artifact-parent-detached"
            output = parent / "artifacts"
            command = _command("TST-artifact-parent-drift", "print('captured')")
            original_validate = execution_artifacts._validate_directory_chain
            validations = 0

            def replace_parent(chain: execution_artifacts._DirectoryChain) -> None:
                nonlocal validations
                validations += 1
                if validations == 3:
                    parent.rename(detached)
                    parent.symlink_to(Path(outside), target_is_directory=True)
                original_validate(chain)

            with patch.object(
                execution_artifacts,
                "_validate_directory_chain",
                side_effect=replace_parent,
            ):
                evidence = facade.LocalExecutionRunner(
                    root,
                    output,
                    snapshot_provider=_StableSnapshotProvider(),
                ).execute(
                    facade.ExecutionPolicy(enabled=True, commands=(command,)),
                    command.command_id,
                )

            execution_directory = detached / "artifacts" / "executions"
            self.assertTrue(parent.is_symlink())
            self.assertEqual(list(Path(outside).iterdir()), [])
            self.assertEqual(list(execution_directory.iterdir()), [])

        self.assertIs(evidence.outcome, facade.ExecutionOutcome.ARTIFACT_FAILED)
        self.assertIn("directory identity changed", evidence.detail)
        self.assertIsNone(evidence.stdout_artifact)
        self.assertIsNone(evidence.stderr_artifact)
        self.assertFalse(evidence.gate_pass)

    @unittest.skipUnless(os.name == "posix", "POSIX process-group semantics required")
    def test_timeout_kills_and_reaps_the_local_process(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _repository(root)
            output = root / "artifacts"
            command = _command(
                "TST-timeout-reap",
                "import os,time; print(os.getpid(), flush=True); time.sleep(10)",
                timeout=0.5,
            )
            evidence = facade.LocalExecutionRunner(root, output).execute(
                facade.ExecutionPolicy(enabled=True, commands=(command,)),
                command.command_id,
            )
            assert evidence.stdout_artifact is not None
            process_id = int(
                (output / evidence.stdout_artifact.path)
                .read_text(encoding="utf-8")
                .strip()
            )

        self.assertIs(evidence.outcome, facade.ExecutionOutcome.TIMED_OUT)
        with self.assertRaises(ProcessLookupError):
            os.kill(process_id, 0)


if __name__ == "__main__":
    unittest.main()
