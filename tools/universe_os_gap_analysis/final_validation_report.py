"""Validate final Markdown claims, scopes, trust, and requirement coverage."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .catalog import NON_ADDITIVE_MATURITY_STATEMENT
from .final_validation_contract import (
    FV_MD_ANCHOR_MISSING,
    FV_MD_OS_CLAIM_EXPANSION,
    FV_MD_REFERENCE_UNRESOLVED,
    FV_MD_SECTION_MISSING,
    FV_MD_STATEMENT_MISSING,
    FV_REQUIREMENT_COVERAGE,
    FV_SUBSTRATE_NONZERO,
    FV_TRUST_ASSUMPTIONS_MISSING,
    FindingSink,
)
from .json_renderer import ASSESSMENT_JSON_ARTIFACT_NAME
from .markdown_renderer import ARTIFACT_NAME as MARKDOWN_ARTIFACT_NAME

_SUBSTRATE_LEVELS: frozenset[str] = frozenset(
    {
        "T2_Freestanding_Substrate",
        "T3_Boot_And_Kernel_Foundation",
        "T4_Isolated_Userspace_Platform",
        "T5_Operable_Universe_OS",
    }
)

_REQUIRED_SECTION_HEADINGS: tuple[str, ...] = (
    "## 1. Executive Conclusion",
    "## 2. Assessment Revision",
    "## 3. Source Inventory",
    "## 4. Current Baseline",
    "## 5. Target Model",
    "## 6. Maturity Rubric",
    "## 7. Capability Matrix",
    "## 8. Gap Register",
    "## 9. Hard-Gate Dependency Graph",
    "## 10. Prioritized Parallel Roadmap",
    "## 11. Evidence Conflicts",
    "## 12. Trust Assumptions",
    "## 13. Non-Claims",
    "## 14. Unvalidated / Unexecuted Evidence",
)

_PREREQUISITE_GATE_SCOPE_FRAGMENT = "passing prerequisite gate proves only"

_OS_CLAIM_EXPANSION_PATTERNS: tuple[str, ...] = (
    (r"proves (?:a |an )?(?:bootable|linked image|linked elf|boot execution|"
     r"kernel|freestanding runtime)"),
    (r"(?:relocatable[- ]object|et_rel|primitive object)[^.\n]{0,80}"
     r"(?:is a bootable|proves .*bootable|linked image|boot execution|"
     r"is a kernel|proves .*kernel)"),
    r"t[2-5]_[a-z_]+ (?:is|are) achieved",
)


def check_markdown(
    model: Mapping[str, Any], markdown: str, sink: FindingSink
) -> None:
    for heading in _REQUIRED_SECTION_HEADINGS:
        if heading not in markdown:
            sink.add(FV_MD_SECTION_MISSING, ("14.1",), (heading,))

    for domain in model.get("domains") or ():
        if isinstance(domain, Mapping):
            domain_id = str(domain.get("id"))
            if domain_id not in markdown:
                sink.add(
                    FV_MD_REFERENCE_UNRESOLVED,
                    ("14.2", "14.4"),
                    (domain_id,),
                    "domain id not referenced in markdown",
                )
    for gap in model.get("gaps") or ():
        if isinstance(gap, Mapping):
            gap_id = str(gap.get("id"))
            if gap_id not in markdown:
                sink.add(
                    FV_MD_REFERENCE_UNRESOLVED,
                    ("14.3", "14.4"),
                    (gap_id,),
                    "gap id not referenced in markdown",
                )

    inventory_paths = {
        str(entry["path"])
        for entry in model.get("sourceInventory") or ()
        if isinstance(entry, Mapping) and entry.get("path") is not None
    }
    anchors_by_path: dict[str, set[str]] = {}
    for entry in model.get("sourceInventory") or ():
        if isinstance(entry, Mapping) and entry.get("path") is not None:
            anchors_by_path.setdefault(str(entry["path"]), set()).update(
                str(anchor) for anchor in (entry.get("stableAnchors") or [])
            )

    cited_paths = set(re.findall(r"`([^`\n]+)` \(", markdown))
    unresolved = sorted(cited_paths - inventory_paths)
    if unresolved:
        sink.add(
            FV_MD_REFERENCE_UNRESOLVED,
            ("14.4",),
            tuple(unresolved[:20]),
            "cited markdown path does not resolve to the source inventory",
        )

    for record in model.get("evidenceRecords") or ():
        if not isinstance(record, Mapping):
            continue
        record_id = str(record.get("id"))
        source_path = str(record.get("sourcePath"))
        if source_path not in cited_paths:
            sink.add(
                FV_MD_REFERENCE_UNRESOLVED,
                ("14.4",),
                (record_id, source_path),
                "evidence source path is not cited in the report",
            )
        location = record.get("location")
        if isinstance(location, Mapping) and location.get("kind") != "LineRange":
            anchors = anchors_by_path.get(source_path, set())
            value = str(location.get("value"))
            if anchors and value not in anchors:
                sink.add(
                    FV_MD_ANCHOR_MISSING,
                    ("14.4", "14.5"),
                    (record_id, source_path, value),
                    "evidence anchor is not present in the source inventory",
                )


def check_status_and_wording(
    model: Mapping[str, Any], markdown: str, sink: FindingSink
) -> None:
    lowered = markdown.lower()
    if (
        NON_ADDITIVE_MATURITY_STATEMENT.lower() not in lowered
        and "non-additive" not in lowered
    ):
        sink.add(
            FV_MD_STATEMENT_MISSING,
            ("3.7", "13.7"),
            (MARKDOWN_ARTIFACT_NAME,),
            "non-additive maturity statement is missing",
        )

    if _PREREQUISITE_GATE_SCOPE_FRAGMENT not in lowered:
        sink.add(
            FV_MD_STATEMENT_MISSING,
            ("13.7",),
            (MARKDOWN_ARTIFACT_NAME,),
            "prerequisite-gate scope statement is missing",
        )

    for pattern in _OS_CLAIM_EXPANSION_PATTERNS:
        match = re.search(pattern, lowered)
        if match:
            sink.add(
                FV_MD_OS_CLAIM_EXPANSION,
                ("13.7",),
                (MARKDOWN_ARTIFACT_NAME,),
                f"report expands a prerequisite gate into an OS claim: {match.group(0)!r}",
            )

    domain_level = {
        str(domain["id"]): str(domain.get("targetLevel"))
        for domain in model.get("domains") or ()
        if isinstance(domain, Mapping) and domain.get("id") is not None
    }
    for assessment in model.get("assessments") or ():
        if not isinstance(assessment, Mapping):
            continue
        domain_id = str(assessment.get("domainId"))
        if domain_level.get(domain_id) not in _SUBSTRATE_LEVELS:
            continue
        if assessment.get("evidenceIds"):
            continue
        raw_score = _as_int(assessment.get("rawScore"))
        effective_score = _as_int(assessment.get("effectiveScore"))
        if (raw_score or 0) > 0 or (effective_score or 0) > 0:
            sink.add(
                FV_SUBSTRATE_NONZERO,
                ("3.6", "10.6", "15.5"),
                (domain_id,),
                "substrate domain without direct evidence has non-zero maturity",
            )


def check_trust_assumptions(
    model: Mapping[str, Any], sink: FindingSink
) -> None:
    assumptions = model.get("assumptions") or ()
    if not assumptions:
        sink.add(
            FV_TRUST_ASSUMPTIONS_MISSING,
            ("9.5", "9.6"),
            (ASSESSMENT_JSON_ARTIFACT_NAME,),
            "no trust assumptions recorded",
        )


def check_requirement_coverage(
    model: Mapping[str, Any], markdown: str, sink: FindingSink
) -> None:
    domains = [
        domain
        for domain in (model.get("domains") or ())
        if isinstance(domain, Mapping)
    ]
    gaps = [
        gap
        for gap in (model.get("gaps") or ())
        if isinstance(gap, Mapping)
    ]
    evidence = [
        record
        for record in (model.get("evidenceRecords") or ())
        if isinstance(record, Mapping)
    ]
    assessments = [
        assessment
        for assessment in (model.get("assessments") or ())
        if isinstance(assessment, Mapping)
    ]
    conclusions = [
        conclusion
        for conclusion in (model.get("observedConclusions") or ())
        if isinstance(conclusion, Mapping)
    ]

    domain_names = " ".join(str(domain.get("name", "")).lower() for domain in domains)
    domain_levels = {str(domain.get("targetLevel")) for domain in domains}
    evidence_statuses = {str(record.get("status")) for record in evidence}
    gap_categories = {str(gap.get("primaryCategory")) for gap in gaps}
    revision_value = model.get("revision")
    revision = revision_value if isinstance(revision_value, Mapping) else {}
    lowered = markdown.lower()

    def has_domain_keyword(*keywords: str) -> bool:
        return any(keyword in domain_names for keyword in keywords)

    def conclusions_cover_initial() -> bool:
        text = " ".join(
            str(conclusion.get("text", "")).lower()
            for conclusion in conclusions
        )
        fragments = (
            "t1_independent_language_platform",
            "unachieved",
            "maturity 0",
            "hosted adjacency",
            "shortest evidence-backed path",
        )
        return all(fragment in text for fragment in fragments)

    coverage: dict[str, bool] = {
        "1": bool(str(revision.get("commitId", "")).strip())
        and bool(str(revision.get("worktreeFingerprint", "")).strip())
        and all(record.get("origin") for record in evidence)
        and len(evidence) > 0,
        "2": set(str(level) for level in (model.get("targetLevels") or ()))
        == {
            "T0_Hosted_Adjacency",
            "T1_Independent_Language_Platform",
            "T2_Freestanding_Substrate",
            "T3_Boot_And_Kernel_Foundation",
            "T4_Isolated_Userspace_Platform",
            "T5_Operable_Universe_OS",
        },
        "3": len(assessments) > 0
        and all(
            _in_range(assessment.get("rawScore"))
            and _in_range(assessment.get("effectiveScore"))
            for assessment in assessments
        )
        and "non-additive" in lowered,
        "4": len(evidence_statuses - {"None"}) >= 2,
        "5": "Language_Gap" in gap_categories,
        "6": has_domain_keyword(
            "memory", "safety", "concurren", "ownership", "unsafe"
        ),
        "7": has_domain_keyword("abi", "backend", "linker", "compil"),
        "8": has_domain_keyword("runtime", "library", "package", "std"),
        "9": has_domain_keyword(
            "observab", "security", "diagnostic", "reliab"
        )
        and bool(model.get("assumptions")),
        "10": has_domain_keyword(
            "kernel", "driver", "userspace", "interrupt", "scheduler", "syscall"
        )
        and {
            "T3_Boot_And_Kernel_Foundation",
            "T4_Isolated_Userspace_Platform",
        }
        <= domain_levels,
        "11": "Ecosystem_Gap" in gap_categories,
        "12": {
            "Language_Gap",
            "Implementation_Gap",
            "Verification_Gap",
            "Ecosystem_Gap",
        }
        <= gap_categories,
        "13": bool(model.get("nonClaims"))
        and _PREREQUISITE_GATE_SCOPE_FRAGMENT in lowered,
        "14": all(
            heading in markdown for heading in _REQUIRED_SECTION_HEADINGS
        ),
        "15": len(conclusions) > 0 and conclusions_cover_initial(),
    }

    for requirement in (str(index) for index in range(1, 16)):
        if not coverage.get(requirement, False):
            sink.add(
                FV_REQUIREMENT_COVERAGE,
                (requirement,),
                (f"requirement.{requirement}",),
                f"requirement {requirement} is not represented in the published report",
            )


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _in_range(value: Any) -> bool:
    number = _as_int(value)
    return number is not None and 0 <= number <= 5


__all__ = [
    "check_markdown",
    "check_requirement_coverage",
    "check_status_and_wording",
    "check_trust_assumptions",
]
