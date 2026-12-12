"""Versioned UniverseOS gate-registry parser and validation facade.

The facade has no dependency on the repository adapter, pipeline, or evaluators.
Callers supply the case IDs and inventoried source paths used to validate
external references.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Set

from .gate_registry_gates import parse_gates, validate_gate_references
from .gate_registry_mappings import (
    parse_current_evidence_bindings,
    parse_domain_mappings,
    parse_source_mappings,
)
from .gate_registry_schema import (
    GATE_REGISTRY_VERSION,
    CurrentDirectEvidenceBinding,
    DomainGateMapping,
    GateDefinition,
    GateRegistryError,
    ParsedGateRegistry,
    SourceDocumentMapping,
    fail,
    reject_unknown_keys,
    strict_json,
)


_ROOT_FIELDS = frozenset(
    {
        "gate_registry_version",
        "gate_naming",
        "gates",
        "domain_gate_mapping",
        "source_doc_mapping",
        "current_evidence_bindings",
    }
)


def parse_gate_registry(
    text: str,
    *,
    source_path: str,
    case_ids: Set[str],
    available_source_paths: Set[str],
    available_direct_source_paths: Set[str] | None = None,
    expected_domain_ids: Iterable[str] | None = None,
    expected_evaluator_gate_ids: Iterable[str] | None = None,
) -> ParsedGateRegistry:
    """Parse and validate one registry document without repository I/O.

    ``available_source_paths`` is the inventory for document mappings.
    ``available_direct_source_paths`` is the narrower inventory authorized to
    act as current ``Source`` evidence.  Existing repository adapters may omit
    the latter because they perform their own category-aware subject check;
    standalone checkers should always provide it explicitly.

    The optional evaluator contract must be supplied as a pair.  When present,
    both domain mappings and evaluator-gate aliases must exactly cover the
    evaluator model, so missing and stale registry entries fail at parse time.
    """

    if (expected_domain_ids is None) != (expected_evaluator_gate_ids is None):
        fail(
            "INV-GATE-SCHEMA",
            "expected domain and evaluator gate IDs must be supplied together",
            "validate-gate-evaluator-contract",
        )

    blocks = re.findall(r"```json\s*\n(.*?)\n```", text, flags=re.DOTALL)
    if len(blocks) != 1:
        fail(
            "INV-GATE-JSON-BLOCK",
            "gate registry must contain exactly one JSON block",
            "extract-gate-registry",
        )
    document = strict_json(blocks[0])
    if not isinstance(document, dict):
        fail(
            "INV-GATE-SCHEMA",
            "gate registry JSON root must be an object",
            "validate-gate-schema",
        )
    reject_unknown_keys(
        document,
        _ROOT_FIELDS,
        "INV-GATE-SCHEMA",
        "gate registry root",
        "validate-gate-schema",
    )

    version = document.get("gate_registry_version")
    if type(version) is not int or version != GATE_REGISTRY_VERSION:
        fail(
            "INV-GATE-VERSION",
            f"gate_registry_version must be integer {GATE_REGISTRY_VERSION}",
            "validate-gate-schema",
        )

    naming = document.get("gate_naming")
    raw_gates = document.get("gates")
    raw_domain_mappings = document.get("domain_gate_mapping")
    raw_source_mappings = document.get("source_doc_mapping")
    raw_current_evidence_bindings = document.get("current_evidence_bindings")
    if not isinstance(naming, dict) or not naming or not all(
        isinstance(key, str) and isinstance(value, str) and value.strip()
        for key, value in naming.items()
    ):
        fail(
            "INV-GATE-SCHEMA",
            "gate_naming must be a non-empty string map",
            "validate-gate-schema",
        )
    if not isinstance(raw_gates, list) or not raw_gates:
        fail(
            "INV-GATE-SCHEMA",
            "gates must be a non-empty list",
            "validate-gate-schema",
        )
    if not isinstance(raw_domain_mappings, dict) or not raw_domain_mappings:
        fail(
            "INV-GATE-SCHEMA",
            "domain_gate_mapping must be a non-empty object",
            "validate-gate-schema",
        )
    if not isinstance(raw_source_mappings, list) or not raw_source_mappings:
        fail(
            "INV-GATE-SCHEMA",
            "source_doc_mapping must be a non-empty list",
            "validate-gate-schema",
        )
    if not isinstance(raw_current_evidence_bindings, list):
        fail(
            "INV-GATE-SCHEMA",
            "current_evidence_bindings must be a list",
            "validate-gate-schema",
        )

    gates = parse_gates(raw_gates, naming, case_ids, source_path)
    used_prefixes = {gate.gate_id.rsplit("-", 1)[0] for gate in gates}
    unused_prefixes = set(naming) - used_prefixes
    if unused_prefixes:
        fail(
            "INV-GATE-ID",
            "gate_naming contains unused prefixes: "
            + ", ".join(sorted(unused_prefixes)),
            "validate-gate-id",
        )
    gate_by_id = {gate.gate_id: gate for gate in gates}
    validate_gate_references(gates, gate_by_id)
    domain_mappings = parse_domain_mappings(raw_domain_mappings, gate_by_id)
    source_mappings = parse_source_mappings(
        raw_source_mappings,
        gate_by_id,
        available_source_paths,
    )
    current_evidence_bindings = parse_current_evidence_bindings(
        raw_current_evidence_bindings,
        gate_by_id,
        domain_mappings,
        case_ids,
        (
            available_source_paths
            if available_direct_source_paths is None
            else available_direct_source_paths
        ),
    )
    registry = ParsedGateRegistry(
        version=version,
        gates=tuple(sorted(gates, key=lambda item: item.gate_id)),
        domain_gate_mappings=tuple(
            sorted(domain_mappings, key=lambda item: item.domain_id)
        ),
        source_mappings=tuple(sorted(source_mappings, key=lambda item: item.path)),
        current_evidence_bindings=tuple(current_evidence_bindings),
    )
    if expected_domain_ids is not None and expected_evaluator_gate_ids is not None:
        validate_registry_evaluator_contract(
            registry,
            domain_ids=expected_domain_ids,
            evaluator_gate_ids=expected_evaluator_gate_ids,
        )
    return registry


def validate_registry_evaluator_contract(
    registry: ParsedGateRegistry,
    *,
    domain_ids: Iterable[str],
    evaluator_gate_ids: Iterable[str],
) -> None:
    """Require exact registry coverage of evaluator-emitted model identities."""

    if not isinstance(registry, ParsedGateRegistry):
        raise TypeError("registry must be a ParsedGateRegistry")
    expected_domains = _contract_ids(domain_ids, "evaluator domain")
    expected_gates = _contract_ids(evaluator_gate_ids, "evaluator gate")
    mapped_domains = {mapping.domain_id for mapping in registry.domain_gate_mappings}
    bound_gates = {
        evaluator_gate_id
        for gate in registry.gates
        for evaluator_gate_id in gate.evaluator_gate_ids
    }
    _require_exact_coverage(
        expected_domains,
        mapped_domains,
        "domain_gate_mapping does not match evaluator domains",
    )
    _require_exact_coverage(
        expected_gates,
        bound_gates,
        "registry evaluator_gate_ids do not match evaluator gates",
    )


def _contract_ids(values: Iterable[str], label: str) -> set[str]:
    materialized = tuple(values)
    if not all(isinstance(value, str) and value.strip() for value in materialized):
        fail(
            "INV-GATE-SCHEMA",
            f"{label} IDs must be non-empty strings",
            "validate-gate-evaluator-contract",
        )
    if len(materialized) != len(set(materialized)):
        fail(
            "INV-GATE-DUPLICATE",
            f"duplicate {label} ID in evaluator contract",
            "validate-gate-evaluator-contract",
        )
    return set(materialized)


def _require_exact_coverage(
    expected: set[str], declared: set[str], message: str
) -> None:
    missing = expected - declared
    stale = declared - expected
    if not missing and not stale:
        return
    details: list[str] = []
    if missing:
        details.append("missing=" + ",".join(sorted(missing)))
    if stale:
        details.append("stale=" + ",".join(sorted(stale)))
    fail(
        "INV-GATE-REFERENCE",
        message + ": " + "; ".join(details),
        "validate-gate-evaluator-contract",
    )


__all__ = [
    "GATE_REGISTRY_VERSION",
    "CurrentDirectEvidenceBinding",
    "DomainGateMapping",
    "GateDefinition",
    "GateRegistryError",
    "ParsedGateRegistry",
    "SourceDocumentMapping",
    "parse_gate_registry",
    "validate_registry_evaluator_contract",
]
