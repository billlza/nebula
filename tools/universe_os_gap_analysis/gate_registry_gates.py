"""Gate definitions, evaluator aliases, and DAG validation for registry v4."""

from __future__ import annotations

from collections.abc import Mapping, Set

from .gate_registry_schema import (
    GATE_ID_PATTERN,
    GATE_STATUS_RANK,
    GateDefinition,
    dependency_cycle,
    fail,
    reject_duplicates,
    reject_unknown_keys,
    required_string,
    string_list,
)
from .identifiers import StableId
from .models import TargetLevel


_GATE_FIELDS = frozenset(
    {
        "id",
        "title",
        "status",
        "owner_area",
        "target_level",
        "depends_on",
        "evaluator_gate_ids",
        "evidence_cases",
        "required_evidence",
        "non_claim",
        "parallel_branch",
        "join_gate_ids",
    }
)

def parse_gates(
    rows: list[object],
    naming: Mapping[object, object],
    case_ids: Set[str],
    source_path: str,
) -> list[GateDefinition]:
    gates: list[GateDefinition] = []
    seen_gate_ids: set[str] = set()
    evaluator_owners: dict[str, str] = {}
    for raw in rows:
        if not isinstance(raw, dict):
            fail(
                "INV-GATE-SCHEMA",
                "every gate must be an object",
                "validate-gate-schema",
            )
        reject_unknown_keys(
            raw,
            _GATE_FIELDS,
            "INV-GATE-SCHEMA",
            "gate definition",
            "validate-gate-schema",
        )
        gate_id = required_string(raw, "id", "INV-GATE-SCHEMA")
        if not GATE_ID_PATTERN.fullmatch(gate_id):
            fail("INV-GATE-ID", f"invalid gate ID: {gate_id}", "validate-gate-id")
        if gate_id in seen_gate_ids:
            fail(
                "INV-GATE-DUPLICATE",
                f"duplicate gate ID: {gate_id}",
                "validate-gate-id",
            )
        seen_gate_ids.add(gate_id)
        prefix = gate_id.rsplit("-", 1)[0]
        if prefix not in naming:
            fail(
                "INV-GATE-ID",
                f"gate ID prefix is not declared: {prefix}",
                "validate-gate-id",
            )

        status = required_string(raw, "status", "INV-GATE-SCHEMA")
        if status not in GATE_STATUS_RANK:
            fail(
                "INV-GATE-SCHEMA",
                f"unknown gate status: {status}",
                "validate-gate-schema",
            )
        target_text = required_string(raw, "target_level", "INV-GATE-SCHEMA")
        try:
            target_level = TargetLevel(target_text)
        except ValueError:
            fail(
                "INV-GATE-SCHEMA",
                f"unknown target_level: {target_text}",
                "validate-gate-schema",
            )

        dependencies = string_list(raw, "depends_on", allow_empty=True)
        evaluator_gate_ids = string_list(
            raw, "evaluator_gate_ids", allow_empty=True
        )
        join_gate_ids = string_list(raw, "join_gate_ids", allow_empty=True)
        evidence_cases = string_list(raw, "evidence_cases", required=False)
        required_evidence = string_list(raw, "required_evidence")
        reject_duplicates(
            dependencies,
            "INV-GATE-DEPENDENCY",
            "dependency",
            "validate-gate-dependencies",
        )
        reject_duplicates(
            evaluator_gate_ids,
            "INV-GATE-DUPLICATE",
            "evaluator gate binding",
            "validate-gate-evaluator-bindings",
        )
        reject_duplicates(
            join_gate_ids,
            "INV-GATE-DUPLICATE",
            "join gate",
            "validate-gate-joins",
        )
        reject_duplicates(
            evidence_cases,
            "INV-GATE-EVIDENCE",
            "evidence case",
            "validate-gate-evidence",
        )
        for evaluator_gate_id in evaluator_gate_ids:
            try:
                StableId(evaluator_gate_id)
            except ValueError:
                fail(
                    "INV-GATE-REFERENCE",
                    f"invalid evaluator gate ID: {evaluator_gate_id}",
                    "validate-gate-evaluator-bindings",
                )
            previous_owner = evaluator_owners.get(evaluator_gate_id)
            if previous_owner is not None:
                fail(
                    "INV-GATE-DUPLICATE",
                    f"evaluator gate {evaluator_gate_id} is bound by both "
                    f"{previous_owner} and {gate_id}",
                    "validate-gate-evaluator-bindings",
                )
            evaluator_owners[evaluator_gate_id] = gate_id

        parallel_branch = raw.get("parallel_branch")
        if parallel_branch is not None and (
            not isinstance(parallel_branch, str) or not parallel_branch.strip()
        ):
            fail(
                "INV-GATE-SCHEMA",
                "parallel_branch must be null or a non-empty string",
                "validate-gate-schema",
            )
        if status != "planned" and not evidence_cases:
            fail(
                "INV-GATE-EVIDENCE",
                f"{gate_id} requires evidence_cases",
                "validate-gate-evidence",
            )
        for case_id in evidence_cases:
            if case_id not in case_ids:
                fail(
                    "INV-GATE-EVIDENCE",
                    f"{gate_id} references unknown evidence case {case_id}",
                    "validate-gate-evidence",
                )

        gates.append(
            GateDefinition(
                gate_id=gate_id,
                title=required_string(raw, "title", "INV-GATE-SCHEMA"),
                status=status,
                owner_area=required_string(raw, "owner_area", "INV-GATE-SCHEMA"),
                target_level=target_level,
                dependency_ids=tuple(dependencies),
                evaluator_gate_ids=tuple(evaluator_gate_ids),
                evidence_case_ids=tuple(evidence_cases),
                required_evidence=tuple(required_evidence),
                non_claim=required_string(raw, "non_claim", "INV-GATE-NON-CLAIM"),
                source_path=source_path,
                parallel_branch=parallel_branch,
                join_gate_ids=tuple(join_gate_ids),
            )
        )
    return gates


def validate_gate_references(
    gates: list[GateDefinition],
    gate_by_id: Mapping[str, GateDefinition],
) -> None:
    for gate in gates:
        for dependency in gate.dependency_ids:
            if dependency not in gate_by_id:
                fail(
                    "INV-GATE-DEPENDENCY",
                    f"{gate.gate_id} references unknown dependency {dependency}",
                    "validate-gate-dependencies",
                )
            if dependency == gate.gate_id:
                fail(
                    "INV-GATE-DEPENDENCY",
                    f"{gate.gate_id} depends on itself",
                    "validate-gate-dependencies",
                )
            if GATE_STATUS_RANK[gate.status] > GATE_STATUS_RANK[gate_by_id[dependency].status]:
                fail(
                    "INV-GATE-DEPENDENCY",
                    f"{gate.gate_id} status outranks dependency {dependency}",
                    "validate-gate-dependencies",
                )
        for join_gate_id in gate.join_gate_ids:
            if join_gate_id not in gate_by_id:
                fail(
                    "INV-GATE-JOIN",
                    f"{gate.gate_id} references unknown join gate {join_gate_id}",
                    "validate-gate-joins",
                )
            if gate.gate_id not in gate_by_id[join_gate_id].dependency_ids:
                fail(
                    "INV-GATE-JOIN",
                    f"join gate {join_gate_id} does not depend on {gate.gate_id}",
                    "validate-gate-joins",
                )

    cycle = dependency_cycle(
        {gate.gate_id: gate.dependency_ids for gate in gates}
    )
    if cycle:
        fail(
            "INV-GATE-DEPENDENCY-CYCLE",
            "dependency cycle: " + " -> ".join(cycle),
            "validate-gate-dependencies",
        )

    declared_joins = {
        join_gate_id for gate in gates for join_gate_id in gate.join_gate_ids
    }
    for join_gate_id in sorted(declared_joins):
        if len(set(gate_by_id[join_gate_id].dependency_ids)) < 2:
            fail(
                "INV-GATE-JOIN",
                f"join gate {join_gate_id} must converge at least two dependency edges",
                "validate-gate-joins",
            )
    branch_members: dict[str, list[GateDefinition]] = {}
    for gate in gates:
        if gate.parallel_branch is not None:
            branch_members.setdefault(gate.parallel_branch, []).append(gate)
    for branch, members in sorted(branch_members.items()):
        if not any(gate.join_gate_ids for gate in members):
            fail(
                "INV-GATE-JOIN",
                f"parallel branch {branch!r} declares no explicit join gate",
                "validate-gate-joins",
            )
