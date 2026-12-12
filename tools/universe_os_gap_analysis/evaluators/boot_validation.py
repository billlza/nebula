"""Import-time structural validation for the boot candidate-chain catalog."""

from __future__ import annotations

from ..catalog import SHORTEST_EVIDENCE_PATH_TEMPLATE
from ..identifiers import StableId
from .boot_specs import BOOT_CHAIN_SPECS


def _validate_chain_against_template() -> None:
    """Fail closed if the boot decomposition diverges from the shortest path."""

    by_id = {node.id: node for node in SHORTEST_EVIDENCE_PATH_TEMPLATE}

    def dependencies(node_id: str) -> set[StableId]:
        return set(by_id[StableId(node_id)].dependency_ids)

    linked_elf_dependencies = dependencies("path-linked-elf")
    required = {
        StableId("path-freestanding-runtime"),
        StableId("path-boot-toolchain"),
        StableId("path-primitive-object"),
    }
    if not required <= linked_elf_dependencies:
        raise ValueError(
            "linked-ELF join must depend on runtime, boot toolchain, and object"
        )
    if StableId("path-linked-elf") not in dependencies("path-boot-media"):
        raise ValueError("boot media must depend on the deterministic linked ELF")
    if StableId("path-boot-media") not in dependencies("path-qemu-execution"):
        raise ValueError("QEMU execution must depend on boot media")
    if dependencies("path-primitive-object"):
        raise ValueError("the primitive ET_REL object gate must be an independent input")


def _validate_specs() -> None:
    """Fail closed on internal inconsistencies in the candidate-chain definition."""

    keys = [spec.key for spec in BOOT_CHAIN_SPECS]
    if len(keys) != len(set(keys)):
        raise ValueError("boot chain keys must be unique")
    known = set(keys)
    ids = {spec.gate_id for spec in BOOT_CHAIN_SPECS}
    if len(ids) != len(BOOT_CHAIN_SPECS):
        raise ValueError("boot gate IDs must be unique")
    for spec in BOOT_CHAIN_SPECS:
        unknown = set(spec.dependency_keys) - known
        if unknown:
            raise ValueError(
                f"gate {spec.key} references unknown dependencies: {unknown}"
            )
        if spec.key in spec.dependency_keys:
            raise ValueError(f"gate {spec.key} cannot depend on itself")

    by_key = {spec.key: spec for spec in BOOT_CHAIN_SPECS}
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(key: str) -> None:
        if key in visiting:
            raise ValueError("boot candidate chain must be acyclic")
        if key in visited:
            return
        visiting.add(key)
        for dependency in by_key[key].dependency_keys:
            visit(dependency)
        visiting.remove(key)
        visited.add(key)

    for key in known:
        visit(key)


def _validate_boot_contracts() -> None:
    """Run all boot structural checks at the facade import boundary."""

    _validate_chain_against_template()
    _validate_specs()
