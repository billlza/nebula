"""Shared types and primitive validators for the UniverseOS gate registry."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import NoReturn

from . import dependency_graph as _dependency_graph
from . import models as _models
from . import public_api_compat as _compat

# Keep direct imports and wildcard imports in their historical order.
dependency_cycle = _dependency_graph.dependency_cycle
EvidenceKind = _models.EvidenceKind
EvidenceStatus = _models.EvidenceStatus
ExecutionState = _models.ExecutionState
TargetLevel = _models.TargetLevel
bind_public_type = _compat.bind_public_type

GATE_REGISTRY_VERSION = 4
GATE_ID_PATTERN = re.compile(r"^UOS-[A-Z]+-\d{3}$")
ALLOWED_GATE_STATUSES = ("planned", "experimental", "candidate", "accepted")
GATE_STATUS_RANK = {
    value: index for index, value in enumerate(ALLOWED_GATE_STATUSES)
}


class GateRegistryError(ValueError):
    """A fail-closed registry error with a stable inventory-facing code."""

    def __init__(self, code: str, message: str, operation: str) -> None:
        self.code = code
        self.message = message
        self.operation = operation
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True, slots=True)
class GateDefinition:
    gate_id: str
    title: str
    status: str
    owner_area: str
    target_level: TargetLevel
    dependency_ids: tuple[str, ...]
    evaluator_gate_ids: tuple[str, ...]
    evidence_case_ids: tuple[str, ...]
    required_evidence: tuple[str, ...]
    non_claim: str
    source_path: str
    parallel_branch: str | None = None
    join_gate_ids: tuple[str, ...] = ()
    execution_state: ExecutionState = field(default=ExecutionState.NOT_RUN, init=False)
    execution_detail: str = field(
        default="gate definition parsed; no current gate execution was performed",
        init=False,
    )


@dataclass(frozen=True, slots=True)
class SourceDocumentMapping:
    path: str
    gate_ids: tuple[str, ...]
    relationship: str


@dataclass(frozen=True, slots=True)
class DomainGateMapping:
    """Exact canonical-gate binding for one evaluator-emitted domain."""

    domain_id: str
    dependency_gate_ids: tuple[str, ...]
    next_hard_gate_id: str


@dataclass(frozen=True, slots=True)
class CurrentDirectEvidenceBinding:
    """Explicit current-evidence admission for one stable repository subject."""

    evidence_kind: EvidenceKind
    subject_id: str
    status: EvidenceStatus
    capability_ids: tuple[str, ...]
    target_levels: tuple[TargetLevel, ...]
    gate_ids: tuple[str, ...]
    relationship: str


@dataclass(frozen=True, slots=True)
class ParsedGateRegistry:
    version: int
    gates: tuple[GateDefinition, ...]
    domain_gate_mappings: tuple[DomainGateMapping, ...]
    source_mappings: tuple[SourceDocumentMapping, ...]
    current_evidence_bindings: tuple[CurrentDirectEvidenceBinding, ...]


# These two value types originated in the public ``adapters`` module.  The
# registry owns their implementation now, while their historical import and
# pickle identity remain stable through that facade.
for _adapter_public_type in (GateDefinition, SourceDocumentMapping):
    bind_public_type(
        _adapter_public_type, "tools.universe_os_gap_analysis.adapters"
    )


def required_string(
    document: Mapping[str, object], key: str, code: str
) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not value.strip():
        fail(code, f"{key} must be a non-empty string", "validate-gate-schema")
    return value


def string_list(
    document: Mapping[str, object],
    key: str,
    *,
    required: bool = True,
    allow_empty: bool = False,
) -> list[str]:
    value = document.get(key)
    if value is None and not required:
        return []
    if not isinstance(value, list) or (not allow_empty and not value):
        fail(
            "INV-GATE-SCHEMA",
            f"{key} must be {'a' if allow_empty else 'a non-empty'} list",
            "validate-gate-schema",
        )
    if not all(isinstance(item, str) and item.strip() for item in value):
        fail(
            "INV-GATE-SCHEMA",
            f"{key} must contain only non-empty strings",
            "validate-gate-schema",
        )
    return list(value)


def strict_json(text: str) -> object:
    def reject_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    try:
        return json.loads(text, object_pairs_hook=reject_duplicates)
    except (json.JSONDecodeError, ValueError) as error:
        raise GateRegistryError(
            "INV-GATE-PARSE", str(error), "parse-gate-registry"
        ) from error


def reject_duplicates(
    values: Iterable[str], code: str, label: str, operation: str
) -> None:
    seen: set[str] = set()
    for value in values:
        if value in seen:
            fail(code, f"duplicate {label}: {value}", operation)
        seen.add(value)


def reject_unknown_keys(
    document: Mapping[object, object],
    allowed: frozenset[str],
    code: str,
    label: str,
    operation: str,
) -> None:
    unknown = sorted(
        key if isinstance(key, str) else repr(key)
        for key in document
        if key not in allowed
    )
    if unknown:
        fail(code, f"{label} contains unknown fields: {', '.join(unknown)}", operation)


def fail(code: str, message: str, operation: str) -> NoReturn:
    raise GateRegistryError(code, message, operation)
