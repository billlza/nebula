"""Revision-binding errors, capture contracts, and immutable snapshots."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .models import ExcludedPath, TagBinding
from .public_api_compat import bind_public_type


FINGERPRINT_DEFERRED = "pending-task-2.2"


class RevisionBindingError(RuntimeError):
    """Structured REV-* failure; no partial revision is exposed."""

    def __init__(self, code: str, message: str, *, operation: str) -> None:
        if not code.startswith("REV-"):
            raise ValueError("revision error codes must start with REV-")
        super().__init__(message)
        self.code = code
        self.operation = operation
        self.message = message

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "operation": self.operation}


@dataclass(frozen=True, slots=True)
class FingerprintCapture:
    """Complete deterministic worktree fingerprint captured by a provider."""

    algorithm: str
    worktree_fingerprint: str
    tracked_diff_hash: str
    untracked_path_set_hash: str
    excluded_paths: tuple[ExcludedPath, ...] = ()

    def __post_init__(self) -> None:
        for name in (
            "algorithm",
            "worktree_fingerprint",
            "tracked_diff_hash",
            "untracked_path_set_hash",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if not all(isinstance(item, ExcludedPath) for item in self.excluded_paths):
            raise TypeError("excluded_paths must contain ExcludedPath values")
        object.__setattr__(
            self,
            "excluded_paths",
            tuple(sorted(self.excluded_paths, key=lambda item: item.path)),
        )

    @classmethod
    def deferred(cls) -> "FingerprintCapture":
        return cls(
            algorithm=FINGERPRINT_DEFERRED,
            worktree_fingerprint=FINGERPRINT_DEFERRED,
            tracked_diff_hash=FINGERPRINT_DEFERRED,
            untracked_path_set_hash=FINGERPRINT_DEFERRED,
        )


class FingerprintProvider(Protocol):
    """Read-only interface for a worktree fingerprint implementation."""

    def capture(
        self, repo_root: Path, assessment_output_paths: tuple[Path, ...]
    ) -> FingerprintCapture: ...


@dataclass(frozen=True, slots=True)
class VersionRead:
    value: str
    identity: tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class RepositoryState:
    commit_id: str
    branch: str
    describe: str
    tags: tuple[TagBinding, ...]
    status: bytes
    version: VersionRead


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.revision"
for _public_type in (RevisionBindingError, FingerprintCapture, FingerprintProvider):
    bind_public_type(_public_type, _PUBLIC_MODULE)
