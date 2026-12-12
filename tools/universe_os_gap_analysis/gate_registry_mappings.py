"""Domain, document, and current-evidence mappings for registry v4."""

from __future__ import annotations

from collections.abc import Mapping, Set
from pathlib import PurePosixPath

from .gate_registry_schema import (
    CurrentDirectEvidenceBinding,
    DomainGateMapping,
    GateDefinition,
    SourceDocumentMapping,
    fail,
    reject_duplicates,
    reject_unknown_keys,
    required_string,
    string_list,
)
from .identifiers import StableId
from .models import EvidenceKind, EvidenceStatus, TargetLevel


_DOMAIN_MAPPING_FIELDS = frozenset(
    {"dependency_gate_ids", "next_hard_gate_id"}
)
_SOURCE_MAPPING_FIELDS = frozenset({"path", "maps_to", "relationship"})
_CURRENT_EVIDENCE_FIELDS = frozenset(
    {
        "kind",
        "subject_id",
        "status",
        "capability_ids",
        "target_levels",
        "gate_ids",
        "relationship",
    }
)
_V4_CURRENT_EVIDENCE_KINDS = frozenset(
    {EvidenceKind.SOURCE, EvidenceKind.TEST_EXECUTION}
)


def parse_domain_mappings(
    rows: Mapping[object, object],
    gate_by_id: Mapping[str, GateDefinition],
) -> list[DomainGateMapping]:
    mappings: list[DomainGateMapping] = []
    for domain_id, raw in rows.items():
        if not isinstance(domain_id, str):
            fail(
                "INV-GATE-SCHEMA",
                "domain_gate_mapping keys must be strings",
                "validate-domain-gate-mappings",
            )
        try:
            StableId(domain_id)
        except ValueError:
            fail(
                "INV-GATE-REFERENCE",
                f"invalid mapped domain ID: {domain_id}",
                "validate-domain-gate-mappings",
            )
        if not isinstance(raw, dict):
            fail(
                "INV-GATE-SCHEMA",
                f"domain mapping for {domain_id} must be an object",
                "validate-domain-gate-mappings",
            )
        reject_unknown_keys(
            raw,
            _DOMAIN_MAPPING_FIELDS,
            "INV-GATE-SCHEMA",
            f"domain mapping {domain_id}",
            "validate-domain-gate-mappings",
        )
        dependency_gate_ids = string_list(raw, "dependency_gate_ids")
        reject_duplicates(
            dependency_gate_ids,
            "INV-GATE-DUPLICATE",
            "domain dependency gate",
            "validate-domain-gate-mappings",
        )
        next_gate = required_string(raw, "next_hard_gate_id", "INV-GATE-SCHEMA")
        for gate_id in (*dependency_gate_ids, next_gate):
            if gate_id not in gate_by_id:
                fail(
                    "INV-GATE-REFERENCE",
                    f"domain {domain_id} references unknown gate {gate_id}",
                    "validate-domain-gate-mappings",
                )
        if next_gate not in dependency_gate_ids:
            fail(
                "INV-GATE-REFERENCE",
                f"domain {domain_id} next_hard_gate_id must be one of its "
                "dependency_gate_ids",
                "validate-domain-gate-mappings",
            )
        mappings.append(
            DomainGateMapping(
                domain_id=domain_id,
                dependency_gate_ids=tuple(dependency_gate_ids),
                next_hard_gate_id=next_gate,
            )
        )
    return mappings


def parse_source_mappings(
    rows: list[object],
    gate_by_id: Mapping[str, GateDefinition],
    available_source_paths: Set[str],
) -> list[SourceDocumentMapping]:
    mappings: list[SourceDocumentMapping] = []
    seen_paths: set[str] = set()
    for raw in rows:
        if not isinstance(raw, dict):
            fail(
                "INV-GATE-SCHEMA",
                "every source mapping must be an object",
                "validate-gate-mappings",
            )
        reject_unknown_keys(
            raw,
            _SOURCE_MAPPING_FIELDS,
            "INV-GATE-SCHEMA",
            "source mapping",
            "validate-gate-mappings",
        )
        mapped_path = required_string(raw, "path", "INV-GATE-SCHEMA")
        if mapped_path in seen_paths:
            fail(
                "INV-GATE-DUPLICATE",
                f"duplicate source mapping: {mapped_path}",
                "validate-gate-mappings",
            )
        seen_paths.add(mapped_path)
        normalized = PurePosixPath(mapped_path)
        if (
            normalized.is_absolute()
            or ".." in normalized.parts
            or normalized.as_posix() != mapped_path
        ):
            fail(
                "INV-GATE-REFERENCE",
                f"unsafe source mapping path: {mapped_path}",
                "validate-gate-mappings",
            )
        if mapped_path not in available_source_paths:
            fail(
                "INV-GATE-REFERENCE",
                f"source mapping is absent from inventory: {mapped_path}",
                "validate-gate-mappings",
            )
        gate_ids = string_list(raw, "maps_to")
        reject_duplicates(
            gate_ids,
            "INV-GATE-DUPLICATE",
            "mapped gate",
            "validate-gate-mappings",
        )
        for gate_id in gate_ids:
            if gate_id not in gate_by_id:
                fail(
                    "INV-GATE-REFERENCE",
                    f"source mapping references unknown gate {gate_id}",
                    "validate-gate-mappings",
                )
        mappings.append(
            SourceDocumentMapping(
                path=mapped_path,
                gate_ids=tuple(gate_ids),
                relationship=required_string(raw, "relationship", "INV-GATE-SCHEMA"),
            )
        )
    return mappings


def parse_current_evidence_bindings(
    rows: list[object],
    gate_by_id: Mapping[str, GateDefinition],
    domain_mappings: list[DomainGateMapping],
    case_ids: Set[str],
    available_direct_source_paths: Set[str],
) -> list[CurrentDirectEvidenceBinding]:
    """Parse exact, scope-bound admissions for current direct evidence.

    Registry v4 intentionally admits only ``Experimental`` here.  Preview and
    GA classifications require stronger release/installation adjudication and
    must not be obtained by widening this repository-local mapping.
    """

    domain_by_id = {mapping.domain_id: mapping for mapping in domain_mappings}
    bindings: list[CurrentDirectEvidenceBinding] = []
    seen_subjects: set[tuple[EvidenceKind, str]] = set()

    for raw in rows:
        if not isinstance(raw, dict):
            fail(
                "INV-GATE-SCHEMA",
                "every current evidence binding must be an object",
                "validate-current-evidence-bindings",
            )
        reject_unknown_keys(
            raw,
            _CURRENT_EVIDENCE_FIELDS,
            "INV-GATE-SCHEMA",
            "current evidence binding",
            "validate-current-evidence-bindings",
        )

        kind_value = required_string(raw, "kind", "INV-GATE-SCHEMA")
        try:
            evidence_kind = EvidenceKind(kind_value)
        except ValueError:
            fail(
                "INV-GATE-SCHEMA",
                f"unsupported current evidence kind: {kind_value}",
                "validate-current-evidence-bindings",
            )
        if evidence_kind is EvidenceKind.ARTIFACT:
            fail(
                "INV-GATE-SCHEMA",
                "current Artifact evidence is not supported in registry v4 "
                "without revision provenance",
                "validate-current-evidence-bindings",
            )
        if evidence_kind not in _V4_CURRENT_EVIDENCE_KINDS:
            fail(
                "INV-GATE-SCHEMA",
                f"current evidence kind must be direct: {kind_value}",
                "validate-current-evidence-bindings",
            )

        status_value = required_string(raw, "status", "INV-GATE-SCHEMA")
        if status_value != EvidenceStatus.EXPERIMENTAL.value:
            fail(
                "INV-GATE-SCHEMA",
                "current evidence status must be Experimental in registry v4",
                "validate-current-evidence-bindings",
            )

        subject_id = required_string(raw, "subject_id", "INV-GATE-SCHEMA")
        subject_key = (evidence_kind, subject_id)
        if subject_key in seen_subjects:
            fail(
                "INV-GATE-DUPLICATE",
                f"duplicate current evidence binding: {kind_value}:{subject_id}",
                "validate-current-evidence-bindings",
            )
        seen_subjects.add(subject_key)

        if evidence_kind is EvidenceKind.SOURCE:
            normalized = PurePosixPath(subject_id)
            if (
                normalized.is_absolute()
                or ".." in normalized.parts
                or normalized.as_posix() != subject_id
            ):
                fail(
                    "INV-GATE-REFERENCE",
                    f"unsafe current source subject: {subject_id}",
                    "validate-current-evidence-bindings",
                )
            if subject_id not in available_direct_source_paths:
                fail(
                    "INV-GATE-REFERENCE",
                    "current source subject is absent from direct source inventory: "
                    f"{subject_id}",
                    "validate-current-evidence-bindings",
                )
        elif (
            evidence_kind is EvidenceKind.TEST_EXECUTION
            and subject_id not in case_ids
        ):
            fail(
                "INV-GATE-REFERENCE",
                f"current test execution references unknown case: {subject_id}",
                "validate-current-evidence-bindings",
            )

        capability_ids = string_list(raw, "capability_ids")
        reject_duplicates(
            capability_ids,
            "INV-GATE-DUPLICATE",
            "current evidence capability",
            "validate-current-evidence-bindings",
        )
        for capability_id in capability_ids:
            if capability_id not in domain_by_id:
                fail(
                    "INV-GATE-REFERENCE",
                    f"current evidence references unknown capability {capability_id}",
                    "validate-current-evidence-bindings",
                )

        target_values = string_list(raw, "target_levels")
        reject_duplicates(
            target_values,
            "INV-GATE-DUPLICATE",
            "current evidence target level",
            "validate-current-evidence-bindings",
        )
        target_levels: list[TargetLevel] = []
        for value in target_values:
            try:
                target_levels.append(TargetLevel(value))
            except ValueError:
                fail(
                    "INV-GATE-SCHEMA",
                    f"unknown current evidence target level: {value}",
                    "validate-current-evidence-bindings",
                )

        gate_ids = string_list(raw, "gate_ids")
        reject_duplicates(
            gate_ids,
            "INV-GATE-DUPLICATE",
            "current evidence gate",
            "validate-current-evidence-bindings",
        )
        for gate_id in gate_ids:
            if gate_id not in gate_by_id:
                fail(
                    "INV-GATE-REFERENCE",
                    f"current evidence references unknown gate {gate_id}",
                    "validate-current-evidence-bindings",
                )
            if gate_by_id[gate_id].status == "planned":
                fail(
                    "INV-GATE-REFERENCE",
                    f"current evidence cannot bind planned gate {gate_id}",
                    "validate-current-evidence-bindings",
                )

        gate_target_levels = {
            gate_by_id[gate_id].target_level for gate_id in gate_ids
        }
        if set(target_levels) != gate_target_levels:
            fail(
                "INV-GATE-REFERENCE",
                "current evidence target_levels must exactly match bound gate "
                "target_level values",
                "validate-current-evidence-bindings",
            )

        for capability_id in capability_ids:
            dependencies = set(domain_by_id[capability_id].dependency_gate_ids)
            if dependencies.isdisjoint(gate_ids):
                fail(
                    "INV-GATE-REFERENCE",
                    f"current evidence has no mapped gate for {capability_id}",
                    "validate-current-evidence-bindings",
                )
        for gate_id in gate_ids:
            if not any(
                gate_id in domain_by_id[capability_id].dependency_gate_ids
                for capability_id in capability_ids
            ):
                fail(
                    "INV-GATE-REFERENCE",
                    f"current evidence gate {gate_id} is unrelated to its capabilities",
                    "validate-current-evidence-bindings",
                )

        if evidence_kind is EvidenceKind.TEST_EXECUTION:
            for gate_id in gate_ids:
                if subject_id not in gate_by_id[gate_id].evidence_case_ids:
                    fail(
                        "INV-GATE-REFERENCE",
                        f"case {subject_id} is not evidence for gate {gate_id}",
                        "validate-current-evidence-bindings",
                    )

        bindings.append(
            CurrentDirectEvidenceBinding(
                evidence_kind=evidence_kind,
                subject_id=subject_id,
                status=EvidenceStatus.EXPERIMENTAL,
                capability_ids=tuple(capability_ids),
                target_levels=tuple(target_levels),
                gate_ids=tuple(gate_ids),
                relationship=required_string(
                    raw, "relationship", "INV-GATE-SCHEMA"
                ),
            )
        )

    return sorted(
        bindings,
        key=lambda item: (item.evidence_kind.value, item.subject_id),
    )
