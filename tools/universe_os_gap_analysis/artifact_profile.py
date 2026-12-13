"""Shared size profile for rendered and validated assessment artifacts."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

MAX_FINAL_ARTIFACT_BYTES = 16 * 1024 * 1024
MAX_FINAL_ARTIFACT_SET_BYTES = 32 * 1024 * 1024


class SizedArtifact(Protocol):
    """A read-only view shared by size validation and publication."""

    @property
    def name(self) -> str: ...

    @property
    def content(self) -> bytes: ...


@dataclass(frozen=True, slots=True)
class ArtifactProfileViolation:
    artifact_name: str
    scope: Literal["artifact", "set"]
    detail: str


def validate_artifact_profile(
    artifacts: Sequence[SizedArtifact],
) -> ArtifactProfileViolation | None:
    total_bytes = 0
    for artifact in artifacts:
        size = len(artifact.content)
        if size > MAX_FINAL_ARTIFACT_BYTES:
            return ArtifactProfileViolation(
                artifact.name,
                "artifact",
                f"artifact exceeds {MAX_FINAL_ARTIFACT_BYTES} bytes",
            )
        total_bytes += size
        if total_bytes > MAX_FINAL_ARTIFACT_SET_BYTES:
            return ArtifactProfileViolation(
                artifact.name,
                "set",
                f"artifact set exceeds {MAX_FINAL_ARTIFACT_SET_BYTES} bytes",
            )
    return None


__all__ = [
    "ArtifactProfileViolation",
    "MAX_FINAL_ARTIFACT_BYTES",
    "MAX_FINAL_ARTIFACT_SET_BYTES",
    "SizedArtifact",
    "validate_artifact_profile",
]
