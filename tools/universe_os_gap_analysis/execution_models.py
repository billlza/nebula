"""Immutable public models for explicit local execution evidence."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Protocol, Sequence

from .identifiers import StableId
from .models import AssessmentRevision, ClosedStrEnum, ExecutionState
from .public_api_compat import bind_public_type
from .revision import RevisionBinder

_PUBLIC_MODULE = f"{__package__}.execution"
_REDACTED = "<redacted>"
_DEFAULT_ARTIFACT_LIMIT = 1024 * 1024
_MAX_ARTIFACT_LIMIT = 16 * 1024 * 1024


class ExecutionOutcome(ClosedStrEnum):
    DISABLED = "Disabled"
    NOT_ALLOWLISTED = "NotAllowlisted"
    SUCCEEDED = "Succeeded"
    NONZERO_EXIT = "NonzeroExit"
    TIMED_OUT = "TimedOut"
    EXECUTABLE_UNAVAILABLE = "ExecutableUnavailable"
    PLATFORM_UNAVAILABLE = "PlatformUnavailable"
    EXECUTION_FAILED = "ExecutionFailed"
    SNAPSHOT_FAILED = "SnapshotFailed"
    ARTIFACT_FAILED = "ArtifactFailed"
    FINGERPRINT_DRIFT = "FingerprintDrift"


class ExecutionValidationState(ClosedStrEnum):
    NOT_RUN = "NotRun"
    VALIDATED = "Validated"
    FAILED = "Failed"
    INVALIDATED = "Invalidated"


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowlistedCommand:
    """One immutable argv template; callers cannot append or replace arguments."""

    command_id: StableId
    executable: Path
    arguments: tuple[str, ...]
    supported_platforms: tuple[str, ...]
    timeout_seconds: float
    visible_argument_indexes: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_id", StableId(self.command_id))
        executable = Path(self.executable)
        if not executable.is_absolute():
            raise ValueError("allowlisted executable must be an absolute local path")
        object.__setattr__(self, "executable", executable)
        arguments = tuple(self.arguments)
        for argument in arguments:
            validate_text("argument", argument, allow_empty=True)
            _utf8(argument, "argument")
            if "\x00" in argument:
                raise ValueError("command arguments must not contain NUL")
        object.__setattr__(self, "arguments", arguments)
        platforms = tuple(sorted(set(self.supported_platforms)))
        if not platforms:
            raise ValueError("supported_platforms must be explicit and non-empty")
        for value in platforms:
            validate_text("supported platform", value)
        object.__setattr__(self, "supported_platforms", platforms)
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be a positive finite number")
        visible = tuple(sorted(set(self.visible_argument_indexes)))
        if any(
            isinstance(index, bool) or not isinstance(index, int) for index in visible
        ):
            raise TypeError("visible argument indexes must be integers")
        if any(index < 0 or index >= len(arguments) for index in visible):
            raise ValueError("visible argument index is outside configured argv")
        object.__setattr__(self, "visible_argument_indexes", visible)

    def redacted_command(self, executable: Path) -> tuple[str, ...]:
        visible = frozenset(self.visible_argument_indexes)
        return (
            executable.name,
            *(
                value if index in visible else _REDACTED
                for index, value in enumerate(self.arguments)
            ),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecutionPolicy:
    """Disabled-by-default policy containing the complete command allowlist."""

    enabled: bool = False
    commands: tuple[AllowlistedCommand, ...] = ()
    max_artifact_bytes: int = _DEFAULT_ARTIFACT_LIMIT

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise TypeError("enabled must be a bool")
        commands = tuple(self.commands)
        if not all(isinstance(item, AllowlistedCommand) for item in commands):
            raise TypeError("commands must contain AllowlistedCommand values")
        ids = [str(item.command_id) for item in commands]
        if len(ids) != len(set(ids)):
            raise ValueError("allowlisted command IDs must be unique")
        object.__setattr__(
            self,
            "commands",
            tuple(sorted(commands, key=lambda item: item.command_id)),
        )
        limit = self.max_artifact_bytes
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or limit < 0
            or limit > _MAX_ARTIFACT_LIMIT
        ):
            raise ValueError(
                f"max_artifact_bytes must be in 0..{_MAX_ARTIFACT_LIMIT}"
            )

    def command(self, command_id: str) -> AllowlistedCommand | None:
        return next(
            (item for item in self.commands if item.command_id == command_id), None
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PlatformSummary:
    system: str
    release: str
    machine: str
    python_implementation: str

    def __post_init__(self) -> None:
        for name in ("system", "release", "machine", "python_implementation"):
            validate_text(name, getattr(self, name))


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentSummary:
    variable_names: tuple[str, ...]
    inherited_variable_names: tuple[str, ...]
    environment_digest: str
    shell_enabled: bool = field(default=False, init=False)
    network_access_requested: bool = field(default=False, init=False)
    interactive_input_inherited: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "variable_names", _unique_texts(self.variable_names))
        object.__setattr__(
            self,
            "inherited_variable_names",
            _unique_texts(self.inherited_variable_names),
        )
        _digest("environment_digest", self.environment_digest)
        if not set(self.inherited_variable_names).issubset(self.variable_names):
            raise ValueError(
                "inherited environment names must be included in variable_names"
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecutionRevisionSnapshot:
    commit_id: str
    branch: str
    version: str
    repository_root_id: StableId
    fingerprint_algorithm: str
    worktree_fingerprint: str
    tracked_diff_hash: str
    untracked_path_set_hash: str

    def __post_init__(self) -> None:
        for name in (
            "commit_id",
            "branch",
            "version",
            "fingerprint_algorithm",
            "worktree_fingerprint",
            "tracked_diff_hash",
            "untracked_path_set_hash",
        ):
            validate_text(name, getattr(self, name))
        object.__setattr__(
            self, "repository_root_id", StableId(self.repository_root_id)
        )

    @classmethod
    def from_revision(cls, revision: AssessmentRevision) -> "ExecutionRevisionSnapshot":
        return cls(
            commit_id=revision.commit_id,
            branch=revision.branch,
            version=revision.version,
            repository_root_id=revision.repository_root_id,
            fingerprint_algorithm=revision.fingerprint_algorithm,
            worktree_fingerprint=revision.worktree_fingerprint,
            tracked_diff_hash=revision.tracked_diff_hash,
            untracked_path_set_hash=revision.untracked_path_set_hash,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecutionArtifactReference:
    path: str
    sha256: str
    observed_stream_sha256: str
    byte_count: int
    observed_byte_count: int
    truncated: bool

    def __post_init__(self) -> None:
        path = PurePosixPath(self.path)
        if (
            not self.path
            or path.is_absolute()
            or ".." in path.parts
            or path.as_posix() != self.path
        ):
            raise ValueError("artifact reference must be a normalized relative path")
        _digest("sha256", self.sha256)
        _digest("observed_stream_sha256", self.observed_stream_sha256)
        for name in ("byte_count", "observed_byte_count"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.byte_count > self.observed_byte_count:
            raise ValueError("stored artifact cannot exceed observed stream length")
        if not isinstance(self.truncated, bool):
            raise TypeError("truncated must be a bool")
        if self.truncated != (self.byte_count < self.observed_byte_count):
            raise ValueError("truncated must describe the stored/observed byte counts")


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecutionEvidence:
    id: StableId
    command_id: str
    argv_digest: str | None
    redacted_command: tuple[str, ...]
    platform: PlatformSummary | None
    environment: EnvironmentSummary | None
    outcome: ExecutionOutcome
    execution_state: ExecutionState
    validation_state: ExecutionValidationState
    exit_status: int | None
    stdout_artifact: ExecutionArtifactReference | None
    stderr_artifact: ExecutionArtifactReference | None
    before_revision: ExecutionRevisionSnapshot | None
    after_revision: ExecutionRevisionSnapshot | None
    detail: str
    gate_pass: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", StableId(self.id))
        validate_text("command_id", self.command_id)
        if self.argv_digest is not None:
            _digest("argv_digest", self.argv_digest)
        command = tuple(self.redacted_command)
        for argument in command:
            validate_text("redacted command item", argument, allow_empty=True)
        object.__setattr__(self, "redacted_command", command)
        if not isinstance(self.outcome, ExecutionOutcome):
            raise TypeError("outcome must be ExecutionOutcome")
        if not isinstance(self.execution_state, ExecutionState):
            raise TypeError("execution_state must be ExecutionState")
        if not isinstance(self.validation_state, ExecutionValidationState):
            raise TypeError("validation_state must be ExecutionValidationState")
        if self.exit_status is not None and (
            isinstance(self.exit_status, bool) or not isinstance(self.exit_status, int)
        ):
            raise TypeError("exit_status must be an integer or None")
        for value, model_type, name in (
            (self.platform, PlatformSummary, "platform"),
            (self.environment, EnvironmentSummary, "environment"),
            (self.stdout_artifact, ExecutionArtifactReference, "stdout_artifact"),
            (self.stderr_artifact, ExecutionArtifactReference, "stderr_artifact"),
            (self.before_revision, ExecutionRevisionSnapshot, "before_revision"),
            (self.after_revision, ExecutionRevisionSnapshot, "after_revision"),
        ):
            if value is not None and not isinstance(value, model_type):
                raise TypeError(f"{name} must be {model_type.__name__} or None")
        validate_text("detail", self.detail)
        passed = (
            self.outcome is ExecutionOutcome.SUCCEEDED
            and self.execution_state is ExecutionState.VALIDATED
            and self.validation_state is ExecutionValidationState.VALIDATED
            and self.exit_status == 0
            and self.before_revision == self.after_revision
            and self.before_revision is not None
        )
        object.__setattr__(self, "gate_pass", passed)


class ExecutionSnapshotProvider(Protocol):
    def capture(
        self, repo_root: Path, assessment_output_paths: tuple[Path, ...]
    ) -> ExecutionRevisionSnapshot: ...


class RevisionExecutionSnapshotProvider:
    """Adapt the Revision Binder to the execution snapshot interface."""

    def __init__(self, binder: RevisionBinder | None = None) -> None:
        self._binder = binder or RevisionBinder()

    def capture(
        self, repo_root: Path, assessment_output_paths: tuple[Path, ...]
    ) -> ExecutionRevisionSnapshot:
        return ExecutionRevisionSnapshot.from_revision(
            self._binder.bind(repo_root, assessment_output_paths)
        )


def sequence_digest(values: Sequence[str]) -> str:
    digest = hashlib.sha256()
    for value in values:
        encoded = _utf8(value, "digest value")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return digest.hexdigest()


def _utf8(value: str, name: str) -> bytes:
    try:
        return value.encode("utf-8", errors="strict")
    except UnicodeError as error:
        raise ValueError(f"{name} must be valid UTF-8 text") from error


def validate_text(name: str, value: object, *, allow_empty: bool = False) -> None:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        qualifier = "text" if allow_empty else "non-empty text"
        raise ValueError(f"{name} must be {qualifier}")


def _unique_texts(values: Sequence[str]) -> tuple[str, ...]:
    normalized = tuple(sorted(set(values)))
    for value in normalized:
        validate_text("collection item", value)
    return normalized


def _digest(name: str, value: str) -> None:
    if len(value) != 64 or any(
        character not in "0123456789abcdef" for character in value
    ):
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")


for _public_type in (
    ExecutionOutcome,
    ExecutionValidationState,
    AllowlistedCommand,
    ExecutionPolicy,
    PlatformSummary,
    EnvironmentSummary,
    ExecutionRevisionSnapshot,
    ExecutionArtifactReference,
    ExecutionEvidence,
    ExecutionSnapshotProvider,
    RevisionExecutionSnapshotProvider,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)


__all__ = [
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
]
