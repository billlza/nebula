"""Map inventoried source categories to descriptive evidence roles."""

from __future__ import annotations

from .models import EvidenceKind, EvidenceScope, SourceCategory, TargetLevel


EvidenceSourceRole = tuple[EvidenceKind | None, bool, EvidenceScope, str, str]


def evidence_source_role(category: SourceCategory) -> EvidenceSourceRole:
    """Return kind, plan flag, default scope, claim prefix, and description."""

    if category is SourceCategory.EXAMPLE:
        return (
            EvidenceKind.EXAMPLE,
            False,
            EvidenceScope(target_levels=(TargetLevel.T0_HOSTED_ADJACENCY,)),
            "example",
            "Hosted example workflow",
        )
    if category is SourceCategory.ROADMAP:
        return (
            EvidenceKind.SPECIFICATION,
            True,
            EvidenceScope(),
            "plan",
            "Roadmap plan",
        )
    if category is SourceCategory.RFC:
        return (EvidenceKind.RFC, True, EvidenceScope(), "plan", "RFC proposal")
    if category in {
        SourceCategory.SPECIFICATION,
        SourceCategory.UNIVERSE_OS_DOCUMENT,
        SourceCategory.GATE_REGISTRY,
    }:
        return (
            EvidenceKind.SPECIFICATION,
            False,
            EvidenceScope(),
            "source",
            "Specification evidence",
        )
    if category in {
        SourceCategory.SOURCE_CODE,
        SourceCategory.README,
        SourceCategory.CHANGELOG,
        SourceCategory.RUNTIME,
        SourceCategory.STANDARD_LIBRARY,
        SourceCategory.OFFICIAL_PACKAGE,
        SourceCategory.BUILD_CONFIGURATION,
    }:
        return (
            EvidenceKind.SOURCE,
            False,
            EvidenceScope(),
            "source",
            "Source evidence",
        )
    return (None, False, EvidenceScope(), "source", "Source evidence")


__all__ = ["EvidenceSourceRole", "evidence_source_role"]
