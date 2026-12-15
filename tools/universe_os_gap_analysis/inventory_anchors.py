"""Stable anchor extraction for bounded inventoried source payloads."""

from __future__ import annotations

import ast
import json
import re
from pathlib import PurePosixPath

from .adapter_io import parse_toml_manifest
from .attestation_metadata import attestation_fields
from .inventory_classification import SOURCE_SUFFIXES, TEXT_SUFFIXES
from .inventory_types import InventoryError
from .models import SourceCategory
from .serialization import load_json_document

_CASE_ID = re.compile(
    r"(?:^|/)((?:ABI|BEN|BLD|CHK|RUN|SAF|TST)-\d+(?:-[A-Za-z0-9-]+)?)(?:/|$)"
)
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
_TOML_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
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
        anchors.update(
            f"CaseId:{match.group(1)}" for match in _CASE_ID.finditer(relative)
        )
        if suffix == ".toml":
            anchors.update(_toml_anchors(text, path))
        elif suffix in {".yml", ".yaml"}:
            anchors.update(_yaml_anchors(text))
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
    if suffix == ".py":
        return _python_symbols(text, relative)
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


def _python_symbols(text: str, relative: str) -> tuple[str, ...]:
    # Parse declarations without importing or executing the inventoried module.
    try:
        module = ast.parse(text.removeprefix("\ufeff"), filename=relative)
    except (SyntaxError, ValueError, RecursionError) as error:
        raise InventoryError(
            "INV-PYTHON-PARSE",
            str(error),
            operation="parse-python-source",
            path=relative,
        ) from error
    # Only statements can declare names here. Handlers and match cases
    # contain statement blocks, but expressions cannot contain declarations.
    pending: list[ast.AST] = [module]
    symbols: set[str] = set()
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.add(f"Symbol:{node.name}")
        pending.extend(
            child
            for child in ast.iter_child_nodes(node)
            if isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case))
        )
    return tuple(sorted(symbols))


def _toml_anchors(text: str, path: PurePosixPath) -> set[str]:
    document = parse_toml_manifest(text, str(path))
    anchors: set[str] = set()
    case_id = document.get("id")
    if path.name == "case.toml" and isinstance(case_id, str) and case_id:
        anchors.add(f"CaseId:{case_id}")

    # Array elements share a path. Only table keys can introduce a new segment.
    pending: list[tuple[str, object]] = [("", document)]
    while pending:
        prefix, value = pending.pop()
        if isinstance(value, list):
            pending.extend(
                (prefix, item) for item in value if isinstance(item, (dict, list))
            )
        elif isinstance(value, dict):
            for key, item in value.items():
                segment = (
                    key
                    if _TOML_BARE_KEY.fullmatch(key)
                    else json.dumps(key, ensure_ascii=False)
                )
                qualified = f"{prefix}.{segment}" if prefix else segment
                anchors.add(f"ManifestKey:{qualified}")
                if isinstance(item, (dict, list)):
                    pending.append((qualified, item))
    return anchors


def _yaml_anchors(text: str) -> tuple[str, ...]:
    keys: set[str] = set()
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
