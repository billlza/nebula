"""Fail-closed admission of explicitly bound current direct evidence.

The gate registry declares *which* stable subjects may represent a current
capability.  This module applies that declaration only after the corresponding
source or execution has met its own validation boundary.  An absent binding, an
unvalidated subject, or a mismatched kind yields no admission and therefore
leaves the collector's status as ``Unknown``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from .evidence_policy import is_direct_implementation
from .gate_registry_schema import CurrentDirectEvidenceBinding
from .identifiers import reference
from .models import (
    EvidenceKind,
    EvidenceRecord,
    EvidenceScope,
    EvidenceStatus,
    ExecutionState,
    RevisionOrigin,
    SourceCategory,
    TargetLevel,
    VerificationState,
)


_CURRENT_SOURCE_ORIGINS = frozenset(
    {RevisionOrigin.COMMITTED_REVISION, RevisionOrigin.CURRENT_WORKTREE}
)
_DIRECT_SOURCE_CATEGORIES = frozenset(
    {
        SourceCategory.SOURCE_CODE,
        SourceCategory.RUNTIME,
        SourceCategory.STANDARD_LIBRARY,
    }
)
# Registry v4 has no revision-provenance contract for artifact bindings.
# Artifact remains a direct evidence kind in evidence_policy for future and
# externally adjudicated records, but it cannot enter through this resolver.
_V4_CURRENT_ADMISSION_KINDS = frozenset(
    {EvidenceKind.SOURCE, EvidenceKind.TEST_EXECUTION}
)


@dataclass(frozen=True, slots=True)
class CurrentEvidenceAdmission:
    """The only status and scope a collector may copy from a binding."""

    status: EvidenceStatus
    scope: EvidenceScope
    relationship: str


class CurrentEvidenceResolver:
    """Resolve exact current-evidence bindings without inference or fallback."""

    def __init__(
        self, bindings: Iterable[CurrentDirectEvidenceBinding]
    ) -> None:
        materialized = tuple(bindings)
        if not all(
            isinstance(binding, CurrentDirectEvidenceBinding)
            for binding in materialized
        ):
            raise TypeError(
                "bindings must contain CurrentDirectEvidenceBinding values"
            )

        by_subject: dict[
            tuple[EvidenceKind, str], CurrentDirectEvidenceBinding
        ] = {}
        for binding in materialized:
            self._validate_binding(binding)
            key = (binding.evidence_kind, binding.subject_id)
            if key in by_subject:
                raise ValueError(
                    "duplicate current evidence binding: "
                    f"{binding.evidence_kind.value}:{binding.subject_id}"
                )
            by_subject[key] = binding
        self._by_subject = by_subject

    @staticmethod
    def _validate_binding(binding: CurrentDirectEvidenceBinding) -> None:
        if binding.evidence_kind not in _V4_CURRENT_ADMISSION_KINDS:
            raise ValueError(
                "current evidence binding kind must be Source or TestExecution"
            )
        if binding.status is not EvidenceStatus.EXPERIMENTAL:
            raise ValueError(
                "current evidence binding status must be Experimental"
            )
        if not binding.subject_id:
            raise ValueError("current evidence subject_id must not be empty")
        if not binding.capability_ids:
            raise ValueError(
                "current evidence binding must name at least one capability"
            )
        if not binding.target_levels:
            raise ValueError(
                "current evidence binding must name at least one target level"
            )
        if not binding.gate_ids:
            raise ValueError(
                "current evidence binding must name at least one gate"
            )
        if not binding.relationship:
            raise ValueError(
                "current evidence binding relationship must not be empty"
            )

    def validate_repository_subjects(
        self,
        *,
        direct_source_subject_ids: Iterable[str],
    ) -> None:
        """Reject Source bindings that cannot resolve exactly."""

        sources = Counter(direct_source_subject_ids)
        for kind, subject_id in self._by_subject:
            if kind is EvidenceKind.SOURCE and sources[subject_id] != 1:
                raise ValueError(
                    "current Source binding must resolve to exactly one inspected "
                    f"direct source: {subject_id} (matches={sources[subject_id]})"
                )

    def validate_capability_targets(
        self, capability_targets: dict[str, TargetLevel]
    ) -> None:
        """Require every binding target to equal its referenced domain targets."""

        if not all(
            isinstance(key, str)
            and key
            and isinstance(value, TargetLevel)
            for key, value in capability_targets.items()
        ):
            raise TypeError(
                "capability_targets must map non-empty IDs to TargetLevel values"
            )
        for binding in self._by_subject.values():
            missing = set(binding.capability_ids) - set(capability_targets)
            if missing:
                raise ValueError(
                    "current evidence binding references unknown assembled "
                    "capabilities: " + ", ".join(sorted(missing))
                )
            expected = {
                capability_targets[capability_id]
                for capability_id in binding.capability_ids
            }
            if set(binding.target_levels) != expected:
                raise ValueError(
                    "current evidence binding target scope does not exactly "
                    f"match its capabilities: {binding.evidence_kind.value}:"
                    f"{binding.subject_id}"
                )

    def for_source(
        self,
        subject_id: str,
        *,
        category: SourceCategory,
        origin: RevisionOrigin,
        inspected: bool,
        execution_state: ExecutionState,
    ) -> CurrentEvidenceAdmission | None:
        binding = self._binding(EvidenceKind.SOURCE, subject_id)
        if binding is None:
            return None
        if (
            category not in _DIRECT_SOURCE_CATEGORIES
            or origin not in _CURRENT_SOURCE_ORIGINS
            or not inspected
            or execution_state is not ExecutionState.VALIDATED
        ):
            return None
        return self._admission(binding)

    def for_test_execution(
        self,
        subject_id: str,
        *,
        gate_pass: bool,
        revision_matches: bool,
    ) -> CurrentEvidenceAdmission | None:
        if not isinstance(gate_pass, bool) or not isinstance(
            revision_matches, bool
        ):
            raise TypeError("gate_pass and revision_matches must be bool values")
        binding = self._binding(EvidenceKind.TEST_EXECUTION, subject_id)
        if binding is None or not gate_pass or not revision_matches:
            return None
        return self._admission(binding)

    def records_for_gate(
        self, gate_id: str, records: Iterable[EvidenceRecord]
    ) -> tuple[EvidenceRecord, ...]:
        """Return only records admitted by exact bindings for ``gate_id``."""

        if not isinstance(gate_id, str) or not gate_id:
            raise ValueError("gate_id must be a non-empty string")
        materialized = tuple(records)
        if not all(isinstance(record, EvidenceRecord) for record in materialized):
            raise TypeError("records must contain EvidenceRecord values")

        admitted: dict[str, EvidenceRecord] = {}
        for binding in self._by_subject.values():
            if gate_id not in binding.gate_ids:
                continue
            for record in materialized:
                if self._record_matches_binding(record, binding):
                    admitted[str(record.id)] = record
        return tuple(admitted[key] for key in sorted(admitted))

    def _binding(
        self, kind: EvidenceKind, subject_id: str
    ) -> CurrentDirectEvidenceBinding | None:
        return self._by_subject.get((kind, subject_id))

    @staticmethod
    def _record_matches_binding(
        record: EvidenceRecord, binding: CurrentDirectEvidenceBinding
    ) -> bool:
        if (
            record.evidence_kind is not binding.evidence_kind
            or record.status is not binding.status
            or record.verification_state is not VerificationState.VALIDATED
            or set(record.scope.capability_ids)
            != {reference(value) for value in binding.capability_ids}
            or set(record.scope.target_levels) != set(binding.target_levels)
        ):
            return False

        if binding.evidence_kind is EvidenceKind.SOURCE:
            return (
                record.origin in _CURRENT_SOURCE_ORIGINS
                and record.claim_key == f"source:{binding.subject_id}"
                and str(record.source_path) == binding.subject_id
            )
        if binding.evidence_kind is not EvidenceKind.TEST_EXECUTION:
            return False
        return (
            record.origin is RevisionOrigin.EXECUTION_ARTIFACT
            and record.claim_key == f"execution:{binding.subject_id}"
        )

    @staticmethod
    def _admission(
        binding: CurrentDirectEvidenceBinding,
    ) -> CurrentEvidenceAdmission:
        return CurrentEvidenceAdmission(
            status=binding.status,
            scope=EvidenceScope(
                capability_ids=tuple(
                    reference(capability_id)
                    for capability_id in binding.capability_ids
                ),
                target_levels=binding.target_levels,
            ),
            relationship=binding.relationship,
        )


def direct_source_categories() -> frozenset[SourceCategory]:
    """Expose the closed source-category set used for subject validation."""

    return _DIRECT_SOURCE_CATEGORIES


def record_applies_to_capability(
    record: EvidenceRecord, capability_id: str, target_level: TargetLevel
) -> bool:
    """Check the exact capability and target scope of one admitted record."""

    if not isinstance(record, EvidenceRecord):
        raise TypeError("record must be an EvidenceRecord")
    if not isinstance(capability_id, str) or not capability_id:
        raise ValueError("capability_id must be a non-empty string")
    if not isinstance(target_level, TargetLevel):
        raise TypeError("target_level must be a TargetLevel")
    return (
        reference(capability_id) in record.scope.capability_ids
        and target_level in record.scope.target_levels
    )


def record_may_describe_capability(
    record: EvidenceRecord, capability_id: str, target_level: TargetLevel
) -> bool:
    """Reject only positive direct evidence bound to a different capability."""

    if not is_direct_implementation(record):
        return True
    return record_applies_to_capability(record, capability_id, target_level)


def is_admitted_implementation(
    record: EvidenceRecord, capability_id: str, target_level: TargetLevel
) -> bool:
    """Require both current direct semantics and exact capability/target scope."""

    return is_direct_implementation(record) and record_applies_to_capability(
        record, capability_id, target_level
    )


__all__ = [
    "CurrentEvidenceAdmission",
    "CurrentEvidenceResolver",
    "direct_source_categories",
    "is_admitted_implementation",
    "record_applies_to_capability",
    "record_may_describe_capability",
]
