"""Shared finding contract and public codes for final artifact validation."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from .json_renderer import (
    ASSESSMENT_JSON_ARTIFACT_NAME,
    ASSESSMENT_SCHEMA_ARTIFACT_NAME,
)
from .manifest import MANIFEST_ARTIFACT_NAME
from .markdown_renderer import ARTIFACT_NAME as MARKDOWN_ARTIFACT_NAME
from .public_api_compat import bind_public_type
from .table_renderer import (
    CAPABILITY_MATRIX_CSV,
    CAPABILITY_MATRIX_JSON,
    GAP_REGISTER_CSV,
    GAP_REGISTER_JSON,
)


FV_ARTIFACT_MISSING = "FV-ARTIFACT-MISSING"
FV_ARTIFACT_CORRUPT = "FV-ARTIFACT-CORRUPT"
FV_SCHEMA_INVALID = "FV-SCHEMA-INVALID"
FV_SCHEMA_VALIDATION = "FV-SCHEMA-VALIDATION"
FV_MODEL_NOT_VALID = "FV-MODEL-NOT-VALID"

FV_TABLE_COUNT = "FV-TABLE-COUNT"
FV_TABLE_MISSING_ROW = "FV-TABLE-MISSING-ROW"
FV_TABLE_FOREIGN_ROW = "FV-TABLE-FOREIGN-ROW"
FV_TABLE_DUPLICATE_ROW = "FV-TABLE-DUPLICATE-ROW"
FV_TABLE_FOREIGN_REFERENCE = "FV-TABLE-FOREIGN-REFERENCE"
FV_TABLE_CSV_JSON_MISMATCH = "FV-TABLE-CSV-JSON-MISMATCH"

FV_MD_SECTION_MISSING = "FV-MD-SECTION-MISSING"
FV_MD_STATEMENT_MISSING = "FV-MD-STATEMENT-MISSING"
FV_MD_REFERENCE_UNRESOLVED = "FV-MD-REFERENCE-UNRESOLVED"
FV_MD_ANCHOR_MISSING = "FV-MD-ANCHOR-MISSING"
FV_MD_OS_CLAIM_EXPANSION = "FV-MD-OS-CLAIM-EXPANSION"

FV_DIGEST_MISMATCH = "FV-DIGEST-MISMATCH"
FV_DIGEST_SIZE_MISMATCH = "FV-DIGEST-SIZE-MISMATCH"
FV_MANIFEST_SELF_DIGEST = "FV-MANIFEST-SELF-DIGEST"
FV_MANIFEST_UNKNOWN_ARTIFACT = "FV-MANIFEST-UNKNOWN-ARTIFACT"
FV_REVISION_MISMATCH = "FV-REVISION-MISMATCH"

FV_SUBSTRATE_NONZERO = "FV-SUBSTRATE-NONZERO"
FV_TRUST_ASSUMPTIONS_MISSING = "FV-TRUST-ASSUMPTIONS-MISSING"
FV_REQUIREMENT_COVERAGE = "FV-REQUIREMENT-COVERAGE"


REQUIRED_ARTIFACTS: tuple[str, ...] = (
    ASSESSMENT_JSON_ARTIFACT_NAME,
    ASSESSMENT_SCHEMA_ARTIFACT_NAME,
    CAPABILITY_MATRIX_CSV,
    CAPABILITY_MATRIX_JSON,
    GAP_REGISTER_CSV,
    GAP_REGISTER_JSON,
    MARKDOWN_ARTIFACT_NAME,
    MANIFEST_ARTIFACT_NAME,
)


@dataclass(frozen=True, slots=True)
class FinalFinding:
    """A single fail-closed finding with governing requirement + object refs."""

    code: str
    requirement_refs: tuple[str, ...]
    object_refs: tuple[str, ...] = ()
    detail: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("finding code must be a non-empty string")
        object.__setattr__(
            self, "requirement_refs", tuple(str(ref) for ref in self.requirement_refs)
        )
        object.__setattr__(
            self, "object_refs", tuple(str(ref) for ref in self.object_refs)
        )


@dataclass(frozen=True, slots=True)
class FinalValidationResult:
    """The single valid / invalid decision over a published artifact set."""

    valid: bool
    findings: tuple[FinalFinding, ...] = ()

    def codes(self) -> frozenset[str]:
        return frozenset(finding.code for finding in self.findings)

    def requirement_refs(self) -> frozenset[str]:
        refs: set[str] = set()
        for finding in self.findings:
            refs.update(finding.requirement_refs)
        return frozenset(refs)


class FindingSink:
    """Accumulate findings and produce the one fail-closed final result."""

    def __init__(self) -> None:
        self._findings: list[FinalFinding] = []

    def add(
        self,
        code: str,
        requirement_refs: Iterable[str],
        object_refs: Iterable[object] = (),
        detail: str = "",
    ) -> None:
        self._findings.append(
            FinalFinding(
                code=code,
                requirement_refs=tuple(str(ref) for ref in requirement_refs),
                object_refs=tuple(str(ref) for ref in object_refs),
                detail=detail,
            )
        )

    def result(self) -> FinalValidationResult:
        findings = tuple(
            sorted(
                self._findings,
                key=lambda finding: (
                    finding.code,
                    finding.requirement_refs,
                    finding.object_refs,
                ),
            )
        )
        return FinalValidationResult(valid=not findings, findings=findings)


# Keep repr/pickle metadata stable for the facade's long-standing public types.
_PUBLIC_MODULE = "tools.universe_os_gap_analysis.final_validation"
for _public_type in (FinalFinding, FinalValidationResult):
    bind_public_type(_public_type, _PUBLIC_MODULE)


__all__ = [
    "FV_ARTIFACT_CORRUPT",
    "FV_ARTIFACT_MISSING",
    "FV_DIGEST_MISMATCH",
    "FV_DIGEST_SIZE_MISMATCH",
    "FV_MANIFEST_SELF_DIGEST",
    "FV_MANIFEST_UNKNOWN_ARTIFACT",
    "FV_MD_ANCHOR_MISSING",
    "FV_MD_OS_CLAIM_EXPANSION",
    "FV_MD_REFERENCE_UNRESOLVED",
    "FV_MD_SECTION_MISSING",
    "FV_MD_STATEMENT_MISSING",
    "FV_MODEL_NOT_VALID",
    "FV_REQUIREMENT_COVERAGE",
    "FV_REVISION_MISMATCH",
    "FV_SCHEMA_INVALID",
    "FV_SCHEMA_VALIDATION",
    "FV_SUBSTRATE_NONZERO",
    "FV_TABLE_COUNT",
    "FV_TABLE_CSV_JSON_MISMATCH",
    "FV_TABLE_DUPLICATE_ROW",
    "FV_TABLE_FOREIGN_REFERENCE",
    "FV_TABLE_FOREIGN_ROW",
    "FV_TABLE_MISSING_ROW",
    "FV_TRUST_ASSUMPTIONS_MISSING",
    "FinalFinding",
    "FinalValidationResult",
    "FindingSink",
    "REQUIRED_ARTIFACTS",
]
