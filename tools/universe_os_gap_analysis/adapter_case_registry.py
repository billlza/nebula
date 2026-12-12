"""Case-manifest and gate-registry adaptation."""

from __future__ import annotations

import re
import tomllib
from typing import Mapping

from .adapter_io import InventoriedSourceReader
from .adapter_models import CaseManifest
from .adapter_validation import fail, required_string
from .gate_registry import GateRegistryError, ParsedGateRegistry, parse_gate_registry
from .inventory_types import InventoryError
from .models import SourceInventoryEntry

_CASE_ID = re.compile(
    r"^(?:ABI|BEN|BLD|CHK|RUN|SAF|TST)-\d{3}(?:-[A-Za-z0-9][A-Za-z0-9-]*)?$"
)
_SUITE_PREFIX = {
    "abi": "ABI",
    "bench": "BEN",
    "build": "BLD",
    "check": "CHK",
    "run": "RUN",
    "safety": "SAF",
    "test": "TST",
}


def parse_case_manifest(
    reader: InventoriedSourceReader, entry: SourceInventoryEntry
) -> CaseManifest:
    """Parse one inventoried case definition without executing it."""

    path = str(entry.path)
    try:
        document = tomllib.loads(reader.text(entry))
    except tomllib.TOMLDecodeError as error:
        raise InventoryError(
            "INV-CASE-PARSE", str(error), operation="parse-case-manifest", path=path
        ) from error
    if not isinstance(document, dict):
        fail(
            "INV-CASE-SCHEMA",
            "case manifest root must be a table",
            "validate-case-schema",
            path,
        )
    case_id = required_string(document, "id", "INV-CASE-SCHEMA", path)
    suite = required_string(document, "suite", "INV-CASE-SCHEMA", path)
    if not _CASE_ID.fullmatch(case_id):
        fail("INV-CASE-ID", f"invalid case ID: {case_id}", "validate-case-id", path)
    if suite not in _SUITE_PREFIX:
        fail(
            "INV-CASE-SCHEMA",
            f"unknown case suite: {suite}",
            "validate-case-schema",
            path,
        )
    if not case_id.startswith(_SUITE_PREFIX[suite] + "-"):
        fail(
            "INV-CASE-ID",
            f"case ID {case_id} does not match suite {suite}",
            "validate-case-id",
            path,
        )
    return CaseManifest(case_id=case_id, suite=suite, path=path)


def parse_repository_gate_registry(
    reader: InventoriedSourceReader,
    entry: SourceInventoryEntry,
    case_ids: frozenset[str],
    inventory_by_path: Mapping[str, SourceInventoryEntry],
) -> ParsedGateRegistry:
    """Parse a gate registry and translate its errors to inventory errors."""

    path = str(entry.path)
    try:
        return parse_gate_registry(
            reader.text(entry),
            source_path=path,
            case_ids=case_ids,
            available_source_paths=inventory_by_path.keys(),
        )
    except GateRegistryError as error:
        raise InventoryError(
            error.code,
            error.message,
            operation=error.operation,
            path=path,
        ) from error


__all__ = ["parse_case_manifest", "parse_repository_gate_registry"]
