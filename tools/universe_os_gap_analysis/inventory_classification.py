"""Deterministic repository path classification for source inventory."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from .models import SourceCategory
from .public_api_compat import bind_public_function

_PUBLIC_MODULE = f"{__package__}.inventory"

SOURCE_SUFFIXES = frozenset(
    {
        ".c",
        ".cc",
        ".cpp",
        ".cxx",
        ".h",
        ".hh",
        ".hpp",
        ".hxx",
        ".java",
        ".js",
        ".jsx",
        ".nb",
        ".py",
        ".rs",
        ".sh",
        ".ts",
        ".tsx",
    }
)
TEXT_SUFFIXES = SOURCE_SUFFIXES | frozenset(
    {".md", ".markdown", ".toml", ".yml", ".yaml", ".json", ".cmake", ".ebnf"}
)
_RELEASE_NOTES = re.compile(
    r"^release[_-]notes(?:[_-].+)?\.md$", re.IGNORECASE
)


def classify_source_path(relative: str) -> SourceCategory | None:
    """Classify one normalized path; classification is exclusive and deterministic."""

    path = PurePosixPath(relative)
    parts = path.parts
    lower_parts = tuple(part.lower() for part in parts)
    name = path.name
    lower_name = name.lower()

    if relative == "docs/universeos/gate_registry.md":
        return SourceCategory.GATE_REGISTRY
    if relative in {"docs/support_matrix.md", "docs/system_profile.md"}:
        return SourceCategory.UNIVERSE_OS_DOCUMENT
    if (
        len(parts) >= 2
        and lower_parts[0] == "docs"
        and (lower_parts[1] == "universeos" or lower_name.startswith("universeos"))
    ):
        return SourceCategory.UNIVERSE_OS_DOCUMENT
    if len(parts) >= 3 and parts[:2] == (".github", "workflows"):
        return (
            SourceCategory.RELEASE_WORKFLOW
            if "release" in lower_name
            else SourceCategory.CI_WORKFLOW
        )
    if lower_parts and lower_parts[0] == "artifacts" and lower_name.endswith(".intoto.jsonl"):
        return SourceCategory.ARTIFACT
    if _RELEASE_NOTES.fullmatch(name):
        return SourceCategory.RELEASE_NOTES
    if lower_name.startswith("readme"):
        return SourceCategory.README
    if lower_name.startswith("roadmap"):
        return SourceCategory.ROADMAP
    if lower_name.startswith("changelog"):
        return SourceCategory.CHANGELOG
    if lower_parts and lower_parts[0] in {"rfc", "rfcs"}:
        return SourceCategory.RFC
    if lower_parts and lower_parts[0] == "spec":
        return SourceCategory.SPECIFICATION
    if name == "CMakeLists.txt" or path.suffix.lower() == ".cmake":
        return SourceCategory.BUILD_CONFIGURATION
    if lower_parts and lower_parts[0] == "tests":
        return SourceCategory.TEST
    if lower_parts and lower_parts[0] == "runtime":
        return SourceCategory.RUNTIME
    if lower_parts and lower_parts[0] == "std":
        return SourceCategory.STANDARD_LIBRARY
    if lower_parts and lower_parts[0] == "official":
        return SourceCategory.OFFICIAL_PACKAGE
    if lower_parts and lower_parts[0] == "examples":
        return SourceCategory.EXAMPLE
    if (
        lower_parts
        and lower_parts[0] == "artifacts"
        and path.suffix.lower() in {".json", ".nebmeta"}
    ):
        return SourceCategory.ARTIFACT
    if path.suffix.lower() in SOURCE_SUFFIXES:
        return SourceCategory.SOURCE_CODE
    return None


bind_public_function(classify_source_path, _PUBLIC_MODULE)


__all__ = ["SOURCE_SUFFIXES", "TEXT_SUFFIXES", "classify_source_path"]
