"""Portable, containment-safe artifact-name validation for publication."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import PurePosixPath
from typing import Protocol


class _NamedArtifact(Protocol):
    @property
    def name(self) -> str: ...


_WINDOWS_INVALID_CHARACTERS = frozenset('<>:"|?*')
_WINDOWS_RESERVED_STEMS = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{index}" for index in range(1, 10)}
    | {f"LPT{index}" for index in range(1, 10)}
)


def _validated_artifact_names(artifacts: Sequence[_NamedArtifact]) -> tuple[str, ...]:
    names = tuple(artifact.name for artifact in artifacts)
    seen: set[str] = set()
    for name in names:
        parts = name.split("/") if isinstance(name, str) else ()
        path = PurePosixPath(name) if isinstance(name, str) else None
        if (
            path is None
            or path.is_absolute()
            or "\\" in name
            or not parts
            or any(part in {"", ".", ".."} for part in parts)
            or any(not _is_portable_path_part(part) for part in parts)
        ):
            raise ValueError(f"artifact name must be a safe relative path: {name!r}")
        portable_name = name.casefold()
        if portable_name in seen:
            raise ValueError(f"duplicate artifact name: {name}")
        seen.add(portable_name)
    for name in names:
        parent = PurePosixPath(name).parent
        while parent != PurePosixPath("."):
            if parent.as_posix().casefold() in seen:
                raise ValueError(f"artifact path conflicts with parent file: {name}")
            parent = parent.parent
    return names


def _is_portable_path_part(part: str) -> bool:
    if part[-1] in {" ", "."}:
        return False
    if any(ord(character) < 32 for character in part):
        return False
    if any(character in _WINDOWS_INVALID_CHARACTERS for character in part):
        return False
    return part.split(".", 1)[0].upper() not in _WINDOWS_RESERVED_STEMS
