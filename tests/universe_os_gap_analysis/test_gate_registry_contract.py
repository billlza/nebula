from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.universe_os_gap_analysis.gate_registry import (
    GateRegistryError,
    parse_gate_registry,
)
from tools.universe_os_gap_analysis.evidence import EvidenceBundle
from tools.universe_os_gap_analysis.gate_registry_composition import (
    build_registry_hard_gates,
)
from tools.universe_os_gap_analysis.gate_registry_schema import (
    CurrentDirectEvidenceBinding,
    GateDefinition,
)
from tools.universe_os_gap_analysis.identifiers import StableId
from tools.universe_os_gap_analysis.models import (
    ConfidenceRating,
    EvidenceKind,
    EvidenceRecord,
    EvidenceScope,
    EvidenceStatus,
    LocationKind,
    MaturityScore,
    RevisionOrigin,
    SourceLocation,
    TargetLevel,
    VerificationState,
)


_CASE_ID = "TST-001-sample"
_EVALUATOR_GATE_ID = "gate-evaluator-one"
_EXPECTED_DOMAINS = {"capability-one", "capability-two"}


def _document() -> dict[str, object]:
    return {
        "gate_registry_version": 4,
        "gate_naming": {
            "UOS-DOC": "documentation gates",
            "UOS-ABI": "ABI gates",
        },
        "current_evidence_bindings": [
            {
                "kind": "Source",
                "subject_id": "frontend/compiler.cpp",
                "status": "Experimental",
                "capability_ids": ["capability-one"],
                "target_levels": ["T1_Independent_Language_Platform"],
                "gate_ids": ["UOS-DOC-001"],
                "relationship": "The source implements one narrow fixture slice.",
            }
        ],
        "domain_gate_mapping": {
            "capability-one": {
                "dependency_gate_ids": ["UOS-DOC-001"],
                "next_hard_gate_id": "UOS-DOC-001",
            },
            "capability-two": {
                "dependency_gate_ids": ["UOS-ABI-001"],
                "next_hard_gate_id": "UOS-ABI-001",
            },
        },
        "source_doc_mapping": [
            {
                "path": "docs/universeos/architecture.md",
                "maps_to": ["UOS-DOC-001", "UOS-ABI-001"],
                "relationship": "Defines the fixture documentation boundary.",
            }
        ],
        "gates": [
            {
                "id": "UOS-DOC-001",
                "title": "Fixture documentation gate",
                "status": "experimental",
                "owner_area": "docs/spec",
                "target_level": "T1_Independent_Language_Platform",
                "depends_on": [],
                "evaluator_gate_ids": [],
                "parallel_branch": None,
                "join_gate_ids": [],
                "required_evidence": ["A versioned documentation contract."],
                "evidence_cases": [_CASE_ID],
                "non_claim": "This gate does not prove a freestanding ABI.",
            },
            {
                "id": "UOS-ABI-001",
                "title": "Fixture ABI gate",
                "status": "planned",
                "owner_area": "abi/freestanding",
                "target_level": "T2_Freestanding_Substrate",
                "depends_on": ["UOS-DOC-001"],
                "evaluator_gate_ids": [_EVALUATOR_GATE_ID],
                "parallel_branch": None,
                "join_gate_ids": [],
                "required_evidence": ["A versioned ABI contract."],
                "non_claim": "This planned gate does not prove an ABI.",
            },
        ],
    }


def _registry_text(document: dict[str, object]) -> str:
    return "# Gate Registry\n\n```json\n" + json.dumps(document, indent=2) + "\n```\n"


def _parse(document: dict[str, object]):
    return parse_gate_registry(
        _registry_text(document),
        source_path="docs/universeos/gate_registry.md",
        case_ids={_CASE_ID},
        available_source_paths={
            "docs/universeos/architecture.md",
            "frontend/compiler.cpp",
        },
        available_direct_source_paths={"frontend/compiler.cpp"},
        expected_domain_ids=_EXPECTED_DOMAINS,
        expected_evaluator_gate_ids={_EVALUATOR_GATE_ID},
    )


class CanonicalGateRegistryContractTests(unittest.TestCase):
    def test_valid_registry_matches_evaluator_contract(self) -> None:
        registry = _parse(_document())

        self.assertEqual(registry.version, 4)
        self.assertEqual(
            {mapping.domain_id for mapping in registry.domain_gate_mappings},
            _EXPECTED_DOMAINS,
        )

    def test_binding_target_must_exactly_match_bound_gate_targets(self) -> None:
        document = _document()
        document["current_evidence_bindings"][0]["target_levels"] = [
            "T2_Freestanding_Substrate"
        ]

        with self.assertRaises(GateRegistryError) as captured:
            _parse(document)

        self.assertEqual(captured.exception.code, "INV-GATE-REFERENCE")
        self.assertIn("exactly match bound gate", captured.exception.message)

    def test_current_evidence_cannot_bind_a_planned_gate(self) -> None:
        document = _document()
        binding = document["current_evidence_bindings"][0]
        binding["capability_ids"] = ["capability-two"]
        binding["target_levels"] = ["T2_Freestanding_Substrate"]
        binding["gate_ids"] = ["UOS-ABI-001"]

        with self.assertRaises(GateRegistryError) as captured:
            _parse(document)

        self.assertEqual(captured.exception.code, "INV-GATE-REFERENCE")
        self.assertIn("cannot bind planned gate", captured.exception.message)

    def test_registry_v4_rejects_artifact_current_evidence(self) -> None:
        document = _document()
        binding = document["current_evidence_bindings"][0]
        binding["kind"] = "Artifact"
        binding["subject_id"] = "Executable:compiler.out.nebmeta"

        with self.assertRaises(GateRegistryError) as captured:
            _parse(document)

        self.assertEqual(captured.exception.code, "INV-GATE-SCHEMA")
        self.assertIn("without revision provenance", captured.exception.message)

    def test_document_cannot_pose_as_direct_source(self) -> None:
        document = _document()
        document["current_evidence_bindings"][0]["subject_id"] = (
            "docs/universeos/architecture.md"
        )

        with self.assertRaises(GateRegistryError) as captured:
            _parse(document)

        self.assertEqual(captured.exception.code, "INV-GATE-REFERENCE")
        self.assertIn("direct source inventory", captured.exception.message)

    def test_missing_and_stale_domain_mappings_fail_model_contract(self) -> None:
        document = _document()
        mapping = document["domain_gate_mapping"].pop("capability-two")
        document["domain_gate_mapping"]["capability-stale"] = mapping

        with self.assertRaises(GateRegistryError) as captured:
            _parse(document)

        self.assertEqual(captured.exception.code, "INV-GATE-REFERENCE")
        self.assertIn("missing=capability-two", captured.exception.message)
        self.assertIn("stale=capability-stale", captured.exception.message)

    def test_empty_evaluator_alias_list_fails_model_contract(self) -> None:
        document = _document()
        document["gates"][1]["evaluator_gate_ids"] = []

        with self.assertRaises(GateRegistryError) as captured:
            _parse(document)

        self.assertEqual(captured.exception.code, "INV-GATE-REFERENCE")
        self.assertIn(f"missing={_EVALUATOR_GATE_ID}", captured.exception.message)

    def test_blank_evaluator_alias_is_rejected_by_schema(self) -> None:
        document = _document()
        document["gates"][1]["evaluator_gate_ids"] = [""]

        with self.assertRaises(GateRegistryError) as captured:
            _parse(document)

        self.assertEqual(captured.exception.code, "INV-GATE-SCHEMA")
        self.assertIn("non-empty strings", captured.exception.message)


class CanonicalGateCompositionTests(unittest.TestCase):
    def test_nonzero_gate_cites_only_exact_current_evidence(self) -> None:
        target = TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM
        direct = EvidenceRecord(
            id=StableId("evidence-direct"),
            claim_key="source:frontend/compiler.cpp",
            claim="Current compiler source implements the fixture slice.",
            status=EvidenceStatus.EXPERIMENTAL,
            source_path="frontend/compiler.cpp",
            location=SourceLocation(
                kind=LocationKind.SYMBOL, value="Symbol:compile"
            ),
            revision_ref="revision-fixture",
            origin=RevisionOrigin.CURRENT_WORKTREE,
            evidence_kind=EvidenceKind.SOURCE,
            confidence=ConfidenceRating.HIGH,
            scope=EvidenceScope(
                capability_ids=("capability-one",), target_levels=(target,)
            ),
            limitations=(),
            trust_assumptions=(),
            verification_state=VerificationState.VALIDATED,
        )
        contextual = EvidenceRecord(
            id=StableId("evidence-context"),
            claim_key="gate:UOS-DOC-001",
            claim="The registry defines the fixture gate.",
            status=EvidenceStatus.EXPERIMENTAL,
            source_path="docs/universeos/gate_registry.md",
            location=SourceLocation(
                kind=LocationKind.MANIFEST_KEY, value="UOS-DOC-001"
            ),
            revision_ref="revision-fixture",
            origin=RevisionOrigin.CURRENT_WORKTREE,
            evidence_kind=EvidenceKind.SPECIFICATION,
            confidence=ConfidenceRating.HIGH,
            scope=EvidenceScope(),
            limitations=(),
            trust_assumptions=(),
            verification_state=VerificationState.VALIDATED,
        )
        bundle = EvidenceBundle(
            records=(direct, contextual),
            by_claim_key={
                direct.claim_key: (direct,),
                contextual.claim_key: (contextual,),
            },
        )
        definition = GateDefinition(
            gate_id="UOS-DOC-001",
            title="Fixture gate",
            status="experimental",
            owner_area="docs/spec",
            target_level=target,
            dependency_ids=(),
            evaluator_gate_ids=(),
            evidence_case_ids=(_CASE_ID,),
            required_evidence=("Current direct implementation evidence.",),
            non_claim="This gate does not prove a freestanding ABI.",
            source_path="docs/universeos/gate_registry.md",
        )
        binding = CurrentDirectEvidenceBinding(
            evidence_kind=EvidenceKind.SOURCE,
            subject_id="frontend/compiler.cpp",
            status=EvidenceStatus.EXPERIMENTAL,
            capability_ids=("capability-one",),
            target_levels=(target,),
            gate_ids=("UOS-DOC-001",),
            relationship="The exact source supports only this gate.",
        )

        gates = build_registry_hard_gates(
            (definition,), (), bundle, (binding,)
        )

        self.assertEqual(gates[0].maturity_score, MaturityScore.NARROW_EXPERIMENT)
        self.assertEqual(
            tuple(str(reference) for reference in gates[0].evidence_ids),
            ("evidence-direct",),
        )


class GateRegistryCheckerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = Path(__file__).resolve().parents[2]
        cls.registry_text = (
            cls.repo_root / "docs/universeos/gate_registry.md"
        ).read_text(encoding="utf-8")

    def _run_checker(self, registry_text: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as directory:
            registry_path = Path(directory) / "gate_registry.md"
            registry_path.write_text(registry_text, encoding="utf-8")
            return subprocess.run(
                [
                    sys.executable,
                    "-W",
                    "error",
                    str(self.repo_root / "scripts/check_universeos_gate_docs.py"),
                    "--repo-root",
                    str(self.repo_root),
                    "--registry",
                    str(registry_path),
                ],
                cwd=self.repo_root,
                check=False,
                capture_output=True,
                text=True,
            )

    def test_checker_does_not_self_authorize_document_as_source(self) -> None:
        mutated = self.registry_text.replace(
            '"subject_id": "scripts/generate_release_sbom.py"',
            '"subject_id": "docs/universeos/architecture.md"',
            1,
        )
        self.assertNotEqual(mutated, self.registry_text)

        result = self._run_checker(mutated)

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("direct source inventory", result.stderr)

    def test_checker_rejects_removed_evaluator_alias(self) -> None:
        payload = json.loads(
            re.findall(r"```json\s*\n(.*?)\n```", self.registry_text, re.DOTALL)[0]
        )
        gate = next(item for item in payload["gates"] if item["evaluator_gate_ids"])
        removed_alias = gate["evaluator_gate_ids"][0]
        gate["evaluator_gate_ids"] = gate["evaluator_gate_ids"][1:]

        result = self._run_checker(_registry_text(payload))

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f"missing={removed_alias}", result.stderr)

    def test_checker_rejects_stale_domain_mapping(self) -> None:
        payload = json.loads(
            re.findall(r"```json\s*\n(.*?)\n```", self.registry_text, re.DOTALL)[0]
        )
        stale_source = "capability-driver-audio"
        payload["domain_gate_mapping"]["capability-stale-fixture"] = (
            payload["domain_gate_mapping"].pop(stale_source)
        )

        result = self._run_checker(_registry_text(payload))

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f"missing={stale_source}", result.stderr)
        self.assertIn("stale=capability-stale-fixture", result.stderr)


if __name__ == "__main__":
    unittest.main()
