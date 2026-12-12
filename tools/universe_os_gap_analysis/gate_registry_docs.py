"""Repository-aware inputs for the standalone gate-registry docs checker."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path, PurePosixPath

from .baseline_evaluations import collect_evaluations
from .claim_guard import guard_evidence
from .current_evidence import direct_source_categories
from .evidence import EvidenceBundle
from .gate_registry_schema import dependency_cycle
from .inventory import classify_source_path


def available_registry_source_paths(
    payload: Mapping[str, object], repo_root: Path
) -> tuple[set[str], set[str]]:
    """Return document and direct-source inventories without trusting a kind tag."""

    source_paths = {
        path
        for row in _rows(payload, "source_doc_mapping")
        if isinstance((path := row.get("path")), str)
        and _is_regular_repo_file(repo_root, path)
    }
    direct_paths = {
        subject
        for row in _rows(payload, "current_evidence_bindings")
        if row.get("kind") == "Source"
        and isinstance((subject := row.get("subject_id")), str)
        and _is_regular_repo_file(repo_root, subject)
        and classify_source_path(subject) in direct_source_categories()
    }
    return source_paths, direct_paths


def evaluator_contract_ids() -> tuple[set[str], set[str]]:
    """Materialize the current pure-evaluator domain and gate identities."""

    bundle = EvidenceBundle(records=(), by_claim_key={})
    evaluation = collect_evaluations(bundle, guard_evidence(bundle))
    return (
        {str(domain.id) for domain in evaluation.domains},
        {str(gate.id) for gate in evaluation.evaluator_gates},
    )


def validate_documented_dependencies(
    gate_ids: set[str],
    gate_statuses: Mapping[str, str],
    gate_dependencies: Mapping[str, tuple[str, ...]],
    status_rank: Mapping[str, int],
) -> list[str]:
    """Collect docs-facing dependency errors while sharing cycle semantics."""

    errors: list[str] = []
    known_graph: dict[str, tuple[str, ...]] = {}
    for gate_id in sorted(gate_dependencies):
        known_dependencies: list[str] = []
        for dependency in gate_dependencies[gate_id]:
            if dependency not in gate_ids:
                errors.append(
                    f"{gate_id}: depends_on references unknown gate {dependency}"
                )
                continue
            if dependency == gate_id:
                continue
            known_dependencies.append(dependency)
            gate_status = gate_statuses.get(gate_id)
            dependency_status = gate_statuses.get(dependency)
            if gate_status is None or dependency_status is None:
                continue
            if status_rank[gate_status] > status_rank[dependency_status]:
                errors.append(
                    f"{gate_id}: status {gate_status} outranks dependency "
                    f"{dependency} status {dependency_status}"
                )
        known_graph[gate_id] = tuple(sorted(known_dependencies))
    known_graph.update(
        (gate_id, ()) for gate_id in gate_ids - known_graph.keys()
    )
    cycle = dependency_cycle(known_graph)
    if cycle:
        errors.append(f"dependency cycle detected: {' -> '.join(cycle)}")
    return errors


def _rows(
    payload: Mapping[str, object], key: str
) -> tuple[Mapping[str, object], ...]:
    value = payload.get(key)
    if not isinstance(value, list):
        return ()
    return tuple(row for row in value if isinstance(row, dict))


def _is_regular_repo_file(repo_root: Path, relative: str) -> bool:
    if "\\" in relative:
        return False
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        return False
    candidate = repo_root
    for part in path.parts:
        candidate /= part
        if candidate.is_symlink():
            return False
    return candidate.is_file()


__all__ = [
    "available_registry_source_paths",
    "evaluator_contract_ids",
    "validate_documented_dependencies",
]
