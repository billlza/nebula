"""Stable anchor extraction for bounded inventoried source payloads."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from .attestation_metadata import attestation_fields
from .inventory_classification import SOURCE_SUFFIXES, TEXT_SUFFIXES
from .inventory_types import InventoryError
from .models import SourceCategory
from .serialization import load_json_document

_CASE_ID = re.compile(
    r"(?:^|/)((?:ABI|BEN|BLD|CHK|RUN|SAF|TST)-\d+(?:-[A-Za-z0-9-]+)?)(?:/|$)"
)
_CASE_ID_FIELD = re.compile(r'^\s*id\s*=\s*["\']([^"\']+)["\']\s*$')
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_SETEXT = re.compile(r"^\s*(?:=+|-+)\s*$")
_DECLARATION = re.compile(
    r"\b(?:class|struct|enum(?:\s+class)?|namespace|interface|trait|protocol|fn|function|def)\s+([A-Za-z_][A-Za-z0-9_:]*)"
)
_C_LIKE_FUNCTION = re.compile(
    r"^\s*"
    r"(?P<prefix>(?:(?:const|static|inline|constexpr|consteval|virtual|explicit|friend|extern|auto)\s+)*"
    r"[A-Za-z_][A-Za-z0-9_:<>.,]*(?:\s*[*&]+)?\s+)"
    r"(?P<name>[A-Za-z_~][A-Za-z0-9_:~]*)\s*"
    r"\([^;{}]*\)\s*"
    r"(?:const\s*)?(?:noexcept(?:\s*\([^)]*\))?\s*)?"
    r"(?:->\s*[^;{]+\s*)?(?:\{|;)",
    re.MULTILINE,
)
_CMAKE_SYMBOL = re.compile(
    r"^\s*(?:add_executable|add_library|function|macro)\s*\(\s*([^\s)]+)",
    re.IGNORECASE,
)
_MANIFEST_SECTION = re.compile(r"^\s*\[\[?([^\]]+)\]\]?\s*(?:#.*)?$")
_MANIFEST_KEY = re.compile(r"^\s*([A-Za-z0-9_.-]+)\s*[:=]")
_YAML_KEY = re.compile(r"^(\s*)([A-Za-z0-9_.-]+):(?:\s|$)")
_IDENTITY_METADATA_KEYS = frozenset(
    {
        "artifact",
        "artifact_kind",
        "artifact_name",
        "cache_schema_version",
        "compiler_schema_version",
        "id",
        "kind",
        "mode",
        "name",
        "predicateType",
        "profile",
        "runtime_profile",
        "schema_version",
        "subject",
        "target",
        "version",
    }
)


def extract_stable_anchors(
    relative: str, category: SourceCategory, payload: bytes | None
) -> tuple[str, ...]:
    """Return deterministic minimal anchors for one inventory entry."""

    anchors = {f"File:{relative}"}
    if payload is None:
        return tuple(sorted(anchors))
    path = PurePosixPath(relative)
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES or path.name == "CMakeLists.txt":
        try:
            text = payload.decode("utf-8", errors="strict")
        except UnicodeError as error:
            raise InventoryError(
                "INV-ADAPTER-DECODE",
                "text evidence is not valid UTF-8",
                operation="extract-stable-anchors",
                path=relative,
            ) from error
        anchors.update(
            _markdown_anchors(text) if suffix in {".md", ".markdown"} else ()
        )
        anchors.update(_symbol_anchors(text, relative))
        anchors.update(_manifest_anchors(text, relative))
        anchors.update(_case_anchors(text, relative))
        if category in {SourceCategory.CI_WORKFLOW, SourceCategory.RELEASE_WORKFLOW}:
            anchors.update(_workflow_job_anchors(text))
    if category is SourceCategory.ARTIFACT:
        if path.name.lower().endswith(".intoto.jsonl"):
            fields = attestation_fields(relative, payload)
            anchors.update(f"ArtifactMetadataKey:{key}" for key in fields)
        elif suffix in {".json", ".nebmeta"}:
            anchors.update(_artifact_metadata_anchors(payload, relative))
    return tuple(sorted(anchors))


def _markdown_anchors(text: str) -> tuple[str, ...]:
    lines = text.splitlines()
    headings: set[str] = set()
    for index, line in enumerate(lines):
        match = _HEADING.match(line)
        if match:
            headings.add(f"Heading:{match.group(1).strip()}")
        elif index and line.strip() and _SETEXT.match(line):
            title = lines[index - 1].strip()
            if title:
                headings.add(f"Heading:{title}")
    return tuple(sorted(headings))


def _symbol_anchors(text: str, relative: str) -> tuple[str, ...]:
    path = PurePosixPath(relative)
    suffix = path.suffix.lower()
    if suffix not in SOURCE_SUFFIXES and path.name != "CMakeLists.txt" and suffix != ".cmake":
        return ()
    symbols: set[str] = set()
    for line in text.splitlines():
        for name in _DECLARATION.findall(line):
            symbols.add(f"Symbol:{name}")
        if "(" in line and (cmake := _CMAKE_SYMBOL.match(line)):
            symbols.add(f"Symbol:{cmake.group(1)}")
    if suffix in {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"}:
        for match in _C_LIKE_FUNCTION.finditer(text):
            symbols.add(f"Symbol:{match.group('name')}")
    return tuple(sorted(symbols))


def _manifest_anchors(text: str, relative: str) -> tuple[str, ...]:
    suffix = PurePosixPath(relative).suffix.lower()
    if suffix not in {".toml", ".yml", ".yaml"}:
        return ()
    keys: set[str] = set()
    if suffix == ".toml":
        section = ""
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            section_match = _MANIFEST_SECTION.match(line)
            if section_match:
                section = section_match.group(1).strip()
                keys.add(f"ManifestKey:{section}")
                continue
            key_match = _MANIFEST_KEY.match(line)
            if key_match:
                key = key_match.group(1)
                keys.add(f"ManifestKey:{section + '.' if section else ''}{key}")
        return tuple(sorted(keys))

    parents: list[tuple[int, str]] = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = _YAML_KEY.match(line)
        if not match:
            continue
        indent = len(match.group(1).replace("\t", "        "))
        key = match.group(2)
        while parents and indent <= parents[-1][0]:
            parents.pop()
        qualified = ".".join([*(item[1] for item in parents), key])
        keys.add(f"ManifestKey:{qualified}")
        parents.append((indent, key))
    return tuple(sorted(keys))


def _case_anchors(text: str, relative: str) -> tuple[str, ...]:
    identifiers = {match.group(1) for match in _CASE_ID.finditer(relative)}
    if PurePosixPath(relative).name == "case.toml":
        for line in text.splitlines():
            match = _CASE_ID_FIELD.match(line)
            if match:
                identifiers.add(match.group(1))
    return tuple(f"CaseId:{item}" for item in sorted(identifiers))


def _workflow_job_anchors(text: str) -> tuple[str, ...]:
    jobs_indent: int | None = None
    job_indent: int | None = None
    jobs: set[str] = set()
    for line in text.splitlines():
        match = _YAML_KEY.match(line)
        if not match:
            continue
        indent = len(match.group(1).replace("\t", "        "))
        key = match.group(2)
        if key == "jobs":
            jobs_indent = indent
            job_indent = None
            continue
        if jobs_indent is not None:
            if indent <= jobs_indent:
                jobs_indent = None
                job_indent = None
            else:
                if job_indent is None:
                    job_indent = indent
                if indent == job_indent:
                    jobs.add(f"WorkflowJob:{key}")
    return tuple(sorted(jobs))


def _artifact_metadata_anchors(payload: bytes, relative: str) -> tuple[str, ...]:
    suffix = PurePosixPath(relative).suffix.lower()
    if suffix == ".nebmeta":
        try:
            text = payload.decode("utf-8", errors="strict")
        except UnicodeError as error:
            raise InventoryError(
                "INV-ARTIFACT-METADATA",
                "artifact metadata is not valid UTF-8",
                operation="extract-artifact-metadata-anchors",
                path=relative,
            ) from error
        anchors: set[str] = set()
        seen: set[str] = set()
        for line_number, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            match = re.fullmatch(r"([A-Za-z0-9_.-]+)=(.*)", stripped)
            if match is None or match.group(1) in seen:
                raise InventoryError(
                    "INV-ARTIFACT-METADATA",
                    f"artifact metadata has an invalid or duplicate field at line {line_number}",
                    operation="extract-artifact-metadata-anchors",
                    path=relative,
                )
            key, value = match.groups()
            seen.add(key)
            anchors.add(f"ArtifactMetadataKey:{key}")
            if key in _IDENTITY_METADATA_KEYS:
                anchors.add(f"ArtifactMetadata:{key}={value[:160]}")
        return tuple(sorted(anchors))

    try:
        document = load_json_document(payload)
    except (ValueError, RecursionError) as error:
        raise InventoryError(
            "INV-ARTIFACT-METADATA",
            "artifact metadata is not valid UTF-8 JSON",
            operation="extract-artifact-metadata-anchors",
            path=relative,
        ) from error
    anchors = set()
    if isinstance(document, dict):
        for key in sorted(document):
            anchors.add(f"ArtifactMetadataKey:{key}")
            value = document[key]
            if key in _IDENTITY_METADATA_KEYS and isinstance(
                value, (str, int, float, bool)
            ):
                rendered = str(value).replace("\n", " ")[:160]
                anchors.add(f"ArtifactMetadata:{key}={rendered}")
    return tuple(sorted(anchors))


__all__ = ["extract_stable_anchors"]
