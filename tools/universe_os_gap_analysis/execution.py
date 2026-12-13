"""Compatibility facade for explicit local-only execution evidence capture."""

from __future__ import annotations

import hashlib
import math
import os
import platform
import signal
import stat
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Protocol, Sequence

from .execution_models import (
    AllowlistedCommand,
    EnvironmentSummary,
    ExecutionArtifactReference,
    ExecutionEvidence,
    ExecutionOutcome,
    ExecutionPolicy,
    ExecutionRevisionSnapshot,
    ExecutionSnapshotProvider,
    ExecutionValidationState,
    PlatformSummary,
    RevisionExecutionSnapshotProvider,
)
from .execution_runner import LocalExecutionRunner
from .identifiers import StableId, stable_id
from .models import AssessmentRevision, ClosedStrEnum, ExecutionState
from .revision import RevisionBinder, RevisionBindingError

# Preserve the historical wildcard imports of this module.
__all__ = [
    "AllowlistedCommand", "AssessmentRevision", "BinaryIO", "ClosedStrEnum",
    "EnvironmentSummary", "ExecutionArtifactReference", "ExecutionEvidence",
    "ExecutionOutcome", "ExecutionPolicy", "ExecutionRevisionSnapshot",
    "ExecutionSnapshotProvider", "ExecutionState", "ExecutionValidationState",
    "LocalExecutionRunner", "Path", "PlatformSummary", "Protocol", "PurePosixPath",
    "RevisionBinder", "RevisionBindingError", "RevisionExecutionSnapshotProvider",
    "Sequence", "StableId", "annotations", "dataclass", "execute_local_command",
    "field", "hashlib", "math", "os", "platform", "signal", "stable_id", "stat",
    "subprocess", "threading",
]

# The otherwise-unused imports above preserve runtime annotation resolution and
# the original module namespace for introspection and star imports.


def execute_local_command(
    repo_root: Path,
    artifact_directory: Path,
    policy: ExecutionPolicy,
    command_id: str,
    *,
    snapshot_provider: ExecutionSnapshotProvider | None = None,
) -> ExecutionEvidence:
    """Convenience API for one explicitly configured local command."""

    return LocalExecutionRunner(
        repo_root, artifact_directory, snapshot_provider=snapshot_provider
    ).execute(policy, command_id)
