"""Reference, coverage, graph, trust, and maturity validator failures.

The parent validator module owns the canonical positive fixture. These cases
exercise independent failure dimensions while keeping that fixture reusable by
the renderer and pipeline suites.
"""

from __future__ import annotations

import dataclasses
import unittest

from tools.universe_os_gap_analysis.identifiers import StableId
from tools.universe_os_gap_analysis.models import (
    EvidenceConflict,
    LocationKind,
    MaturityScore,
    SourceCategory,
    SourceLocation,
    TargetLevel,
)
from tools.universe_os_gap_analysis.validator import (
    CNF_UNKNOWN_EVIDENCE,
    EVD_UNKNOWN_PATH,
    EVD_UNKNOWN_REFERENCE,
    INV_MISSING_CATEGORY,
    MAT_NO_EVIDENCE_NONZERO,
    RPT_DOMAIN_ASSESSMENT_PARITY,
    RPT_INITIAL_CONCLUSION,
    RPT_MISSING_SECTION,
    RPT_TARGET_LEVELS,
    RPT_UNKNOWN_DOMAIN,
    validate_assessment_model,
)

from .test_validator import (
    _README_ANCHOR,
    _README_PATH,
    _SPEC_ANCHOR,
    _codes,
    _hosted_assessment,
    _hosted_gate,
    _kernel_assessment,
    _kernel_gate,
    _record,
    build_valid_model,
)


class FailClosedReferenceTests(unittest.TestCase):
    def test_missing_referenced_evidence_record_fails_closed(self) -> None:
        model = build_valid_model()
        result = validate_assessment_model(
            dataclasses.replace(model, evidence_records=())
        )
        self.assertFalse(result.valid)
        self.assertIn(EVD_UNKNOWN_REFERENCE, _codes(result))
        offending = {
            reference
            for finding in result.findings
            if finding.code == EVD_UNKNOWN_REFERENCE
            for reference in finding.object_refs
        }
        self.assertIn("ev-hosted", offending)

    def test_assessment_for_unknown_domain_fails_closed(self) -> None:
        model = build_valid_model()
        stray = dataclasses.replace(
            _kernel_assessment(), domain_id="domain-missing"
        )
        result = validate_assessment_model(
            dataclasses.replace(
                model, assessments=(_hosted_assessment(), stray)
            )
        )
        self.assertFalse(result.valid)
        codes = _codes(result)
        self.assertIn(RPT_UNKNOWN_DOMAIN, codes)
        self.assertIn(RPT_DOMAIN_ASSESSMENT_PARITY, codes)

    def test_conflict_referencing_unknown_evidence_fails_closed(self) -> None:
        model = build_valid_model()
        bad_conflict = EvidenceConflict(
            id=StableId("conflict-bad"),
            claim_key="dangling",
            evidence_ids=("ev-hosted", "ev-ghost"),
            incompatible_values=("a", "b"),
            locations=(
                SourceLocation(kind=LocationKind.HEADING, value=_README_ANCHOR),
                SourceLocation(kind=LocationKind.HEADING, value=_SPEC_ANCHOR),
            ),
            blocking=True,
        )
        result = validate_assessment_model(
            dataclasses.replace(model, conflicts=(bad_conflict,))
        )
        self.assertFalse(result.valid)
        self.assertIn(CNF_UNKNOWN_EVIDENCE, _codes(result))

    def test_evidence_path_absent_from_inventory_fails_closed(self) -> None:
        model = build_valid_model()
        stray = _record(
            record_id="ev-stray",
            source_path="not/in/inventory.md",
            anchor="Ghost",
        )
        result = validate_assessment_model(
            dataclasses.replace(
                model, evidence_records=(*model.evidence_records, stray)
            )
        )
        self.assertFalse(result.valid)
        self.assertIn(EVD_UNKNOWN_PATH, _codes(result))


class FailClosedCoverageTests(unittest.TestCase):
    def test_missing_required_source_category_fails_closed(self) -> None:
        model = build_valid_model()
        trimmed = tuple(
            entry
            for entry in model.source_inventory
            if entry.category is not SourceCategory.RUNTIME
        )
        result = validate_assessment_model(
            dataclasses.replace(model, source_inventory=trimmed)
        )
        self.assertFalse(result.valid)
        self.assertIn(INV_MISSING_CATEGORY, _codes(result))

    def test_incomplete_target_model_fails_closed(self) -> None:
        model = build_valid_model()
        result = validate_assessment_model(
            dataclasses.replace(
                model,
                target_levels=(
                    TargetLevel.T0_HOSTED_ADJACENCY,
                    TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
                ),
            )
        )
        self.assertFalse(result.valid)
        self.assertIn(RPT_TARGET_LEVELS, _codes(result))

    def test_missing_mandatory_section_fails_closed(self) -> None:
        result = validate_assessment_model(
            dataclasses.replace(build_valid_model(), non_claims=())
        )
        self.assertFalse(result.valid)
        self.assertIn(RPT_MISSING_SECTION, _codes(result))


class FailClosedGraphTests(unittest.TestCase):
    def test_cyclic_hard_gate_graph_fails_closed(self) -> None:
        model = build_valid_model()
        hosted_gate = dataclasses.replace(
            _hosted_gate(), dependency_ids=("gate-kernel",)
        )
        result = validate_assessment_model(
            dataclasses.replace(
                model, hard_gates=(hosted_gate, _kernel_gate())
            )
        )
        self.assertFalse(result.valid)
        self.assertTrue(
            any(code.startswith("GRF-") for code in _codes(result)),
            msg=f"expected a GRF-* finding, got {_codes(result)}",
        )


class FailClosedTrustTests(unittest.TestCase):
    def test_unrecorded_trust_assumption_fails_closed(self) -> None:
        model = build_valid_model()
        risky = _record(
            record_id="ev-hosted",
            source_path=_README_PATH,
            anchor=_README_ANCHOR,
            claim="The build relies on a trusted toolchain to link artifacts.",
        )
        result = validate_assessment_model(
            dataclasses.replace(
                model, evidence_records=(risky, model.evidence_records[1])
            )
        )
        self.assertFalse(result.valid)
        self.assertTrue(
            any(code.startswith("CLM-") for code in _codes(result)),
            msg=f"expected a CLM-* finding, got {_codes(result)}",
        )


class FailClosedMaturityTests(unittest.TestCase):
    def test_substrate_domain_without_evidence_cannot_score_nonzero(self) -> None:
        model = build_valid_model()
        nonzero_kernel = _kernel_assessment(
            raw=MaturityScore.REPEATABLE_REPOSITORY_IMPLEMENTATION,
            effective=MaturityScore.REPEATABLE_REPOSITORY_IMPLEMENTATION,
            evidence_ids=(),
        )
        result = validate_assessment_model(
            dataclasses.replace(
                model,
                assessments=(_hosted_assessment(), nonzero_kernel),
            )
        )
        self.assertFalse(result.valid)
        codes = _codes(result)
        self.assertIn(MAT_NO_EVIDENCE_NONZERO, codes)
        self.assertIn(RPT_INITIAL_CONCLUSION, codes)
