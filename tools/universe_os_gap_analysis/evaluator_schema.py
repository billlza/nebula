"""Immutable declarative checklist schema shared by capability evaluators."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .identifiers import RepositoryPath, StableId, stable_id
from .models import ClosedStrEnum, EvidenceKind, TargetLevel
from .public_api_compat import bind_public_type


_PUBLIC_MODULE = f"{__package__}.evaluator"


class EvidenceLayer(ClosedStrEnum):
    """Separated specification, implementation, policy, and test layers."""

    SPECIFICATION = "Specification"
    PARSER_TYPECHECKER = "ParserTypechecker"
    COMPATIBILITY_POLICY = "CompatibilityPolicy"
    TEST_GATE = "TestGate"


def path_entries(values: Iterable[str]) -> tuple[str, ...]:
    """Validate exact file paths and ``dir/`` directory-prefix entries."""

    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str) or not value:
            raise ValueError("path entries must be non-empty strings")
        if value.endswith("/"):
            RepositoryPath(value[:-1])
            seen.add(value)
        else:
            seen.add(str(RepositoryPath(value)))
    return tuple(sorted(seen))


def nonempty_strings(values: Iterable[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("expected non-empty strings")
        seen.add(value)
    return tuple(sorted(seen))


def path_matches(source_path: str, entry: str) -> bool:
    """Match an exact repository file or a trailing-slash directory prefix."""

    if entry.endswith("/"):
        return source_path == entry[:-1] or source_path.startswith(entry)
    return source_path == entry


@dataclass(frozen=True, slots=True, kw_only=True)
class ChecklistItem:
    """A single declarative capability check with separated evidence layers."""

    key: str
    title: str
    aspect: str
    specification_paths: tuple[str, ...] = ()
    implementation_entries: tuple[str, ...] = ()
    compatibility_policy_paths: tuple[str, ...] = ()
    test_gate_refs: tuple[str, ...] = ()
    allowed_evidence_kinds: tuple[EvidenceKind, ...] = ()
    known_non_claims: tuple[str, ...] = ()
    acceptance_evidence: tuple[str, ...] = ()
    recommended_owner_area: str = "Language & type system"
    dependency_criticality: int = 0
    safety_impact: int = 0
    claim_risk: int = 0
    target_unblock_value: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not self.key.strip():
            raise ValueError("checklist item key must be a non-empty string")
        for name in ("title", "aspect", "recommended_owner_area"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        object.__setattr__(self, "specification_paths", path_entries(self.specification_paths))
        object.__setattr__(self, "implementation_entries", path_entries(self.implementation_entries))
        object.__setattr__(
            self, "compatibility_policy_paths", path_entries(self.compatibility_policy_paths)
        )
        object.__setattr__(self, "test_gate_refs", nonempty_strings(self.test_gate_refs))
        object.__setattr__(self, "known_non_claims", nonempty_strings(self.known_non_claims))
        object.__setattr__(self, "acceptance_evidence", nonempty_strings(self.acceptance_evidence))
        kinds = tuple(self.allowed_evidence_kinds)
        if not all(isinstance(kind, EvidenceKind) for kind in kinds):
            raise TypeError("allowed_evidence_kinds must contain EvidenceKind values")
        object.__setattr__(
            self,
            "allowed_evidence_kinds",
            tuple(sorted(set(kinds), key=lambda kind: kind.value)),
        )
        if not self.acceptance_evidence:
            raise ValueError("each checklist item must define acceptance evidence")
        for name in (
            "dependency_criticality",
            "safety_impact",
            "claim_risk",
            "target_unblock_value",
        ):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")

    @property
    def item_id(self) -> StableId:
        return stable_id("checklist", self.key)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeclarativeChecklist:
    """A domain-level checklist and its ordered capability items."""

    domain_key: str
    name: str
    target_level: TargetLevel
    description: str
    mandatory_for_target: bool = True
    items: tuple[ChecklistItem, ...] = ()

    def __post_init__(self) -> None:
        for name in ("domain_key", "name", "description"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(self.target_level, TargetLevel):
            raise TypeError("target_level must be a TargetLevel")
        if not isinstance(self.mandatory_for_target, bool):
            raise TypeError("mandatory_for_target must be a bool")
        items = tuple(self.items)
        if not items:
            raise ValueError("a checklist must define at least one item")
        if not all(isinstance(item, ChecklistItem) for item in items):
            raise TypeError("items must contain ChecklistItem values")
        keys = [item.key for item in items]
        if len(keys) != len(set(keys)):
            raise ValueError("checklist item keys must be unique")
        object.__setattr__(self, "items", tuple(sorted(items, key=lambda item: item.key)))

    @property
    def domain_id(self) -> StableId:
        return stable_id("domain", self.domain_key)


for _public_type in (EvidenceLayer, ChecklistItem, DeclarativeChecklist):
    bind_public_type(_public_type, _PUBLIC_MODULE)


__all__ = [
    "ChecklistItem",
    "DeclarativeChecklist",
    "EvidenceLayer",
    "nonempty_strings",
    "path_entries",
    "path_matches",
]
