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
    FV_MODEL_NOT_VALID,
    FV_REQUIREMENT_COVERAGE,
    FV_SUBSTRATE_NONZERO,
    FV_TRUST_ASSUMPTIONS_MISSING,
    FindingSink,
)
from .json_renderer import ASSESSMENT_JSON_ARTIFACT_NAME
from .markdown_renderer import ARTIFACT_NAME as MARKDOWN_ARTIFACT_NAME
from .markdown_renderer import markdown_report
from .model_normalization import valid_maturity_score
from .models import AssessmentModel, LocationKind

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


def check_markdown(model: AssessmentModel, markdown: str, sink: FindingSink) -> None:
    for heading in _REQUIRED_SECTION_HEADINGS:
        if heading not in markdown:
            sink.add(FV_MD_SECTION_MISSING, ("14.1",), (heading,))

    if markdown != markdown_report(model):
        sink.add(
            FV_MODEL_NOT_VALID,
            ("14.1", "14.4", "14.7"),
            (MARKDOWN_ARTIFACT_NAME,),
            "narrative does not match the embedded assessment",
        )

    # Matrix rows end the first cell with "(domain-id)"; gap rows start
    # with the gap ID. Index these once instead of rescanning the entire
    # document for every domain and gap.
    domain_ids: set[str] = set()
    gap_ids: set[str] = set()
    for line in markdown.splitlines():
        if line.startswith("| "):
            first, _, _ = line[2:].partition(" | ")
            gap_ids.add(first)
            if first.endswith(")"):
                domain_ids.add(first[:-1].rpartition("(")[2])
    for domain in model.domains:
        if domain.id not in domain_ids:
            sink.add(
                FV_MD_REFERENCE_UNRESOLVED,
                ("14.2", "14.4"),
                (domain.id,),
                "domain id not referenced in the matrix",
            )
    for gap in model.gaps:
        if gap.id not in gap_ids:
            sink.add(
                FV_MD_REFERENCE_UNRESOLVED,
                ("14.3", "14.4"),
                (gap.id,),
                "gap id not referenced in the register",
            )

    anchors_by_path: dict[str, set[str]] = {}
    for entry in model.source_inventory:
        anchors_by_path.setdefault(entry.path, set()).update(entry.stable_anchors)

    cited_paths = set(re.findall(r"`([^`\n]+)` \(", markdown))
    unresolved = sorted(cited_paths - anchors_by_path.keys())
    if unresolved:
        sink.add(
            FV_MD_REFERENCE_UNRESOLVED,
            ("14.4",),
            tuple(unresolved[:20]),
            "cited markdown path does not resolve to the source inventory",
        )

    for record in model.evidence_records:
        if record.source_path not in cited_paths:
            sink.add(
                FV_MD_REFERENCE_UNRESOLVED,
                ("14.4",),
                (record.id, record.source_path),
                "evidence source path is not cited in the report",
            )
        anchors = anchors_by_path.get(record.source_path)
        if (
            record.location.kind is not LocationKind.LINE_RANGE
            and anchors
            and record.location.value not in anchors
        ):
            sink.add(
                FV_MD_ANCHOR_MISSING,
                ("14.4", "14.5"),
                (record.id, record.source_path, record.location.value),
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
        if assessment["rawScore"] > 0 or assessment["effectiveScore"] > 0:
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
        "2": set(model["targetLevels"])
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
            valid_maturity_score(assessment.get("rawScore"))
            and valid_maturity_score(assessment.get("effectiveScore"))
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


__all__ = [
    "check_markdown",
    "check_requirement_coverage",
    "check_status_and_wording",
    "check_trust_assumptions",
]
