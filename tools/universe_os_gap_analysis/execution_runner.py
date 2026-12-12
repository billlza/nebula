"""Fail-closed orchestration for explicitly allowlisted local commands."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

from .execution_artifacts import artifact_reference, persist_artifacts
from .execution_context import controlled_environment, platform_summary
from .execution_models import (
    EnvironmentSummary,
    ExecutionEvidence,
    ExecutionOutcome,
    ExecutionPolicy,
    ExecutionRevisionSnapshot,
    ExecutionSnapshotProvider,
    ExecutionValidationState,
    PlatformSummary,
    RevisionExecutionSnapshotProvider,
    sequence_digest,
    validate_text,
)
from .execution_process import CapturedStream, run_process, terminate_process
from .identifiers import stable_id
from .models import ExecutionState
from .public_api_compat import bind_public_type
from .revision import RevisionBindingError

_PUBLIC_MODULE = f"{__package__}.execution"
class LocalExecutionRunner:
    """Run only configured local argv templates and produce fail-closed evidence."""

    def __init__(
        self,
        repo_root: Path,
        artifact_directory: Path,
        *,
        snapshot_provider: ExecutionSnapshotProvider | None = None,
    ) -> None:
        root = repo_root.expanduser().resolve(strict=True)
        if not root.is_dir():
            raise ValueError("repository root must be a directory")
        artifact = artifact_directory.expanduser()
        if not artifact.is_absolute():
            artifact = root / artifact
        # Canonicalize only the parent before any allowlisted process runs.  The
        # final component must remain unresolved so a symbolic-link replacement
        # is rejected by the descriptor-relative artifact writer instead of
        # silently following it.
        artifact = artifact.parent.resolve(strict=False) / artifact.name
        if artifact == root:
            raise ValueError("execution artifact directory must not be the repository root")
        if artifact.is_symlink():
            raise ValueError(
                "execution artifact directory must not be a symbolic link"
            )
        self._root = root
        self._artifact_directory = artifact
        self._snapshot_provider = (
            snapshot_provider or RevisionExecutionSnapshotProvider()
        )

    def execute(self, policy: ExecutionPolicy, command_id: str) -> ExecutionEvidence:
        if not isinstance(policy, ExecutionPolicy):
            raise TypeError("policy must be ExecutionPolicy")
        validate_text("command_id", command_id)
        if not policy.enabled:
            return self._not_run(
                command_id,
                ExecutionOutcome.DISABLED,
                "local execution is disabled",
            )
        command = policy.command(command_id)
        if command is None:
            return self._not_run(
                command_id,
                ExecutionOutcome.NOT_ALLOWLISTED,
                "command ID is not present in the explicit local allowlist",
            )

        host_platform = platform_summary()
        environment, environment_summary = controlled_environment()
        executable, executable_error = self._resolve_executable(command.executable)
        argv = (str(executable or command.executable), *command.arguments)
        argv_digest = sequence_digest(argv)
        redacted = command.redacted_command(executable or command.executable)
        before, snapshot_error = self._snapshot()
        if snapshot_error is not None:
            return self._result(
                command_id=command_id,
                argv_digest=argv_digest,
                redacted=redacted,
                platform_summary=host_platform,
                environment_summary=environment_summary,
                outcome=ExecutionOutcome.SNAPSHOT_FAILED,
                state=ExecutionState.FAILED,
                validation=ExecutionValidationState.INVALIDATED,
                detail=snapshot_error,
            )

        capture_stdout: CapturedStream | None = None
        capture_stderr: CapturedStream | None = None
        exit_status: int | None = None
        if host_platform.system not in command.supported_platforms:
            outcome = ExecutionOutcome.PLATFORM_UNAVAILABLE
            state = ExecutionState.UNAVAILABLE
            detail = (
                f"platform {host_platform.system!r} is not configured for this command"
            )
        elif executable_error is not None:
            outcome, state, detail = executable_error
        else:
            assert executable is not None
            outcome, exit_status, capture_stdout, capture_stderr, detail = self._run(
                executable,
                command.arguments,
                environment,
                command.timeout_seconds,
                policy.max_artifact_bytes,
            )
            state = (
                ExecutionState.VALIDATED
                if outcome is ExecutionOutcome.SUCCEEDED
                else ExecutionState.FAILED
            )

        after, after_error = self._snapshot()
        validation = (
            ExecutionValidationState.VALIDATED
            if outcome is ExecutionOutcome.SUCCEEDED
            else ExecutionValidationState.FAILED
        )
        if after_error is not None:
            outcome = ExecutionOutcome.SNAPSHOT_FAILED
            state = ExecutionState.FAILED
            validation = ExecutionValidationState.INVALIDATED
            detail = after_error
            artifact_references_allowed = False
        elif before != after:
            outcome = ExecutionOutcome.FINGERPRINT_DRIFT
            state = ExecutionState.FAILED
            validation = ExecutionValidationState.INVALIDATED
            detail = (
                "repository revision or worktree fingerprint changed during execution"
            )
            artifact_references_allowed = False
        else:
            artifact_references_allowed = True

        evidence = self._result(
            command_id=command_id,
            argv_digest=argv_digest,
            redacted=redacted,
            platform_summary=host_platform,
            environment_summary=environment_summary,
            outcome=outcome,
            state=state,
            validation=validation,
            exit_status=exit_status,
            before=before,
            after=after,
            stdout_capture=capture_stdout,
            stderr_capture=capture_stderr,
            include_artifact_references=artifact_references_allowed,
            detail=detail,
        )
        if not artifact_references_allowed:
            return evidence
        if capture_stdout is None or capture_stderr is None:
            return evidence
        try:
            self._persist_artifacts(
                evidence, capture_stdout.stored, capture_stderr.stored
            )
        except OSError as error:
            return self._result(
                command_id=command_id,
                argv_digest=argv_digest,
                redacted=redacted,
                platform_summary=host_platform,
                environment_summary=environment_summary,
                outcome=ExecutionOutcome.ARTIFACT_FAILED,
                state=ExecutionState.FAILED,
                validation=ExecutionValidationState.INVALIDATED,
                exit_status=exit_status,
                before=before,
                after=after,
                detail=f"execution artifacts could not be persisted: {error}",
            )
        return evidence

    def _snapshot(self) -> tuple[ExecutionRevisionSnapshot | None, str | None]:
        try:
            value = self._snapshot_provider.capture(
                self._root, (self._artifact_directory,)
            )
            if not isinstance(value, ExecutionRevisionSnapshot):
                raise TypeError("snapshot provider returned an invalid model")
            return value, None
        except RevisionBindingError as error:
            return None, f"{error.code}: {error.message}"
        except (OSError, TypeError, ValueError) as error:
            return None, f"execution snapshot failed: {error}"

    @staticmethod
    def _resolve_executable(
        configured: Path,
    ) -> tuple[
        Path | None,
        tuple[ExecutionOutcome, ExecutionState, str] | None,
    ]:
        try:
            executable = configured.resolve(strict=True)
            metadata = executable.stat()
        except FileNotFoundError:
            return None, (
                ExecutionOutcome.EXECUTABLE_UNAVAILABLE,
                ExecutionState.UNAVAILABLE,
                "configured executable is unavailable",
            )
        except OSError as error:
            return None, (
                ExecutionOutcome.EXECUTION_FAILED,
                ExecutionState.FAILED,
                f"configured executable could not be inspected: {error}",
            )
        if not stat.S_ISREG(metadata.st_mode) or not os.access(executable, os.X_OK):
            return None, (
                ExecutionOutcome.EXECUTION_FAILED,
                ExecutionState.FAILED,
                "configured executable is not an executable regular file",
            )
        return executable, None

    def _run(
        self,
        executable: Path,
        arguments: tuple[str, ...],
        environment: dict[str, str],
        timeout_seconds: float,
        artifact_limit: int,
    ) -> tuple[
        ExecutionOutcome,
        int | None,
        CapturedStream | None,
        CapturedStream | None,
        str,
    ]:
        return run_process(
            self._root,
            executable,
            arguments,
            environment,
            timeout_seconds,
            artifact_limit,
            self._terminate,
        )

    @staticmethod
    def _terminate(process: subprocess.Popen[bytes]) -> None:
        terminate_process(process)

    def _not_run(
        self, command_id: str, outcome: ExecutionOutcome, detail: str
    ) -> ExecutionEvidence:
        return self._result(
            command_id=command_id,
            argv_digest=None,
            redacted=(),
            platform_summary=None,
            environment_summary=None,
            outcome=outcome,
            state=ExecutionState.NOT_RUN,
            validation=ExecutionValidationState.NOT_RUN,
            detail=detail,
        )

    def _result(
        self,
        *,
        command_id: str,
        argv_digest: str | None,
        redacted: tuple[str, ...],
        platform_summary: PlatformSummary | None,
        environment_summary: EnvironmentSummary | None,
        outcome: ExecutionOutcome,
        state: ExecutionState,
        validation: ExecutionValidationState,
        detail: str,
        exit_status: int | None = None,
        before: ExecutionRevisionSnapshot | None = None,
        after: ExecutionRevisionSnapshot | None = None,
        stdout_capture: CapturedStream | None = None,
        stderr_capture: CapturedStream | None = None,
        include_artifact_references: bool = True,
    ) -> ExecutionEvidence:
        identity = stable_id(
            "execution-evidence",
            command_id,
            argv_digest or "",
            outcome.value,
            exit_status,
            before.worktree_fingerprint if before else "",
            after.worktree_fingerprint if after else "",
            stdout_capture.observed_digest if stdout_capture else "",
            stderr_capture.observed_digest if stderr_capture else "",
        )
        return ExecutionEvidence(
            id=identity,
            command_id=command_id,
            argv_digest=argv_digest,
            redacted_command=redacted,
            platform=platform_summary,
            environment=environment_summary,
            outcome=outcome,
            execution_state=state,
            validation_state=validation,
            exit_status=exit_status,
            stdout_artifact=(
                artifact_reference(identity, "stdout", stdout_capture)
                if include_artifact_references
                else None
            ),
            stderr_artifact=(
                artifact_reference(identity, "stderr", stderr_capture)
                if include_artifact_references
                else None
            ),
            before_revision=before,
            after_revision=after,
            detail=detail,
        )

    def _persist_artifacts(
        self, evidence: ExecutionEvidence, stdout: bytes, stderr: bytes
    ) -> None:
        persist_artifacts(self._artifact_directory, evidence, stdout, stderr)


bind_public_type(LocalExecutionRunner, _PUBLIC_MODULE)


__all__ = ["LocalExecutionRunner"]
