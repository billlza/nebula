"""Deterministic evidence matching for the application evaluator."""

from __future__ import annotations

from collections.abc import Iterable

from ..evidence_policy import record_text
from ..models import EvidenceRecord, EvidenceStatus, Ownership


_HOST_OWNED_MARKERS: tuple[str, ...] = (
    "host-owned",
    "host owned",
    "host os",
    "host operating system",
    "host toolkit",
    "host platform",
    "host library",
    "host framework",
    "thin-host",
    "thin host",
    "native host adapter",
    "host security service",
    "host crypto",
    "host tls",
)

_OPERATIONS_OWNED_MARKERS: tuple[str, ...] = (
    "operations-owned",
    "operations owned",
    "release engineering",
    "release pipeline",
    "release operations",
    "operational process",
    "signing pipeline",
    "distribution channel",
    "rollout",
    "ops-owned",
)

_NEBULA_OWNED_MARKERS: tuple[str, ...] = (
    "nebula-owned",
    "nebula owned",
    "nebula cli",
    "nebula compiler",
    "nebula std",
    "nebula runtime",
    "nebula package",
)

_SCOPED_RELEASE_MARKERS: tuple[str, ...] = (
    "compiler/tooling",
    "compiler tooling",
    "tooling ga",
    "linux backend sdk",
    "backend sdk",
    "backend-sdk",
    "hosted release",
    "scoped release",
)

_SCOPED_RELEASE_STATUSES: frozenset[EvidenceStatus] = frozenset(
    {
        EvidenceStatus.COMPILER_TOOLING_GA,
        EvidenceStatus.BACKEND_SDK_GA,
    }
)

_PREVIEW_STATUSES: frozenset[EvidenceStatus] = frozenset(
    {
        EvidenceStatus.INSTALLED_PREVIEW,
        EvidenceStatus.REPO_PREVIEW,
    }
)


def contains_markers(text: str, markers: Iterable[str]) -> bool:
    """Return whether normalized evidence text contains any marker."""

    return any(marker in text for marker in markers)


def match_records(
    records: tuple[EvidenceRecord, ...], markers: tuple[str, ...]
) -> tuple[EvidenceRecord, ...]:
    """Select records by the evaluator's stable claim-key/claim vocabulary."""

    return tuple(
        record for record in records if contains_markers(record_text(record), markers)
    )


def is_scoped_release(record: EvidenceRecord) -> bool:
    """Return whether evidence is limited to hosted release scope."""

    if record.status in _SCOPED_RELEASE_STATUSES:
        return True
    return contains_markers(record_text(record), _SCOPED_RELEASE_MARKERS)


def text_ownership(record: EvidenceRecord) -> Ownership | None:
    """Recognise an owner from text only when explicit scope is unavailable."""

    text = record_text(record)
    # Host-owned takes precedence: a hosted asset can never be interpreted as
    # a Nebula-owned OS-substrate capability.
    if contains_markers(text, _HOST_OWNED_MARKERS):
        return Ownership.HOST_OWNED
    if contains_markers(text, _OPERATIONS_OWNED_MARKERS):
        return Ownership.OPERATIONS_OWNED
    if contains_markers(text, _NEBULA_OWNED_MARKERS):
        return Ownership.NEBULA_OWNED
    return None


def has_preview_status(records: Iterable[EvidenceRecord]) -> bool:
    """Return whether any matched record is in a declared preview tier."""

    return any(record.status in _PREVIEW_STATUSES for record in records)


__all__ = [
    "contains_markers",
    "has_preview_status",
    "is_scoped_release",
    "match_records",
    "text_ownership",
]
