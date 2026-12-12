from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.universe_os_gap_analysis.test_inventory import _revision, _write_fixture
from tools.universe_os_gap_analysis import adapt_repository_evidence
from tools.universe_os_gap_analysis.inventory import InventoryError, discover_source_inventory
from tools.universe_os_gap_analysis.models import ExecutionState, SourceCategory


def _registry(*, evidence: str = "TST-001-sample", dependency: str | None = None) -> str:
    depends_on = [] if dependency is None else [dependency]
    document = {
        "gate_registry_version": 4,
        "gate_naming": {"UOS-DOC": "documentation gates"},
        "domain_gate_mapping": {
            "domain-fixture": {
                "dependency_gate_ids": ["UOS-DOC-001"],
                "next_hard_gate_id": "UOS-DOC-001",
            }
        },
        "source_doc_mapping": [{
            "path": "docs/universeos/architecture.md",
            "maps_to": ["UOS-DOC-001"],
            "relationship": "Defines the fixture documentation boundary.",
        }],
        "current_evidence_bindings": [
            {
                "kind": "Source",
                "subject_id": "frontend/compiler.cpp",
                "status": "Experimental",
                "capability_ids": ["domain-fixture"],
                "target_levels": ["T1_Independent_Language_Platform"],
                "gate_ids": ["UOS-DOC-001"],
                "relationship": "Fixture compiler source implements a narrow slice.",
            },
            {
                "kind": "TestExecution",
                "subject_id": evidence,
                "status": "Experimental",
                "capability_ids": ["domain-fixture"],
                "target_levels": ["T1_Independent_Language_Platform"],
                "gate_ids": ["UOS-DOC-001"],
                "relationship": "A validated fixture case run supplies execution evidence.",
            },
        ],
        "gates": [{
            "id": "UOS-DOC-001",
            "title": "Fixture documentation gate",
            "status": "experimental",
            "owner_area": "docs/spec",
            "target_level": "T1_Independent_Language_Platform",
            "depends_on": depends_on,
            "evaluator_gate_ids": [],
            "parallel_branch": None,
            "join_gate_ids": [],
            "required_evidence": ["A versioned documentation contract."],
            "evidence_cases": [evidence],
            "non_claim": "This definition does not prove current runtime execution.",
        }],
    }
    return "# Gate Registry\n\n```json\n" + json.dumps(document, indent=2) + "\n```\n"


def _mutated_registry(mutate) -> str:
    text = _registry()
    payload = text.split("```json\n", 1)[1].rsplit("\n```", 1)[0]
    document = json.loads(payload)
    mutate(document)
    return "# Gate Registry\n\n```json\n" + json.dumps(document, indent=2) + "\n```\n"


def _write_adapter_fixture(root: Path) -> None:
    _write_fixture(root)
    (root / "docs/universeos/gate_registry.md").write_text(_registry(), encoding="utf-8")
    (root / ".github/workflows/ci.yml").write_text(
        "name: ci\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - uses: actions/upload-artifact@v4\n        with:\n"
        "          name: fixture-reports\n          path: reports/*.json\n",
        encoding="utf-8",
    )
    (root / "artifacts/release-manifest.json").write_text(
        json.dumps({
            "version": "1.2.3",
            "repository": "example/fixture",
            "artifacts": [{"name": "nebula-v1.2.3-linux.tar.gz"}],
            "backend_sdks": [],
            "sboms": [{
                "name": "nebula-v1.2.3-linux.spdx.json",
                "subject": "nebula-v1.2.3-linux.tar.gz",
            }],
            "attestations": [],
            "metadata": {
                "checksums": {"name": "SHA256SUMS.txt"},
                "manifest": {"name": "release-manifest.json"},
            },
        }),
        encoding="utf-8",
    )


class AdapterFixtureTests(unittest.TestCase):
    def test_definitions_history_and_unavailable_assets_are_not_current_execution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            inventory = discover_source_inventory(root, _revision(clean=False))
            bundle = adapt_repository_evidence(root, inventory)

        self.assertEqual(bundle.gate_registry_version, 4)
        self.assertEqual([gate.gate_id for gate in bundle.gates], ["UOS-DOC-001"])
        self.assertEqual(bundle.gates[0].target_level.value, "T1_Independent_Language_Platform")
        self.assertEqual(bundle.domain_gate_mappings[0].domain_id, "domain-fixture")
        self.assertEqual(len(bundle.current_evidence_bindings), 2)
        self.assertIs(bundle.gates[0].execution_state, ExecutionState.NOT_RUN)
        self.assertIs(bundle.cases[0].execution_state, ExecutionState.NOT_RUN)
        self.assertTrue(all(job.execution_state is ExecutionState.NOT_RUN for job in bundle.workflow_jobs))
        self.assertTrue(all(item.execution_state is ExecutionState.NOT_RUN for item in bundle.release_metadata))
        self.assertIn(
            "ReleaseManifest", {item.metadata_kind for item in bundle.artifact_metadata}
        )
        self.assertTrue(any(
            item.execution_state is ExecutionState.UNAVAILABLE
            and item.identity == "build:fixture-reports"
            for item in bundle.artifact_metadata
        ))
        self.assertTrue(all(
            "execut" in (gate.execution_detail or "").lower() for gate in bundle.gates
        ))

    def test_malformed_duplicate_and_unknown_gate_references_fail_closed(self) -> None:
        mutations = {
            "unknown evidence": (
                lambda text: text.replace("TST-001-sample", "TST-999-missing"),
                "INV-GATE-EVIDENCE",
            ),
            "unknown dependency": (
                lambda _text: _registry(dependency="UOS-DOC-999"),
                "INV-GATE-DEPENDENCY",
            ),
            "duplicate mapping": (
                lambda text: text.replace(
                    '"maps_to": [\n        "UOS-DOC-001"\n      ]',
                    '"maps_to": ["UOS-DOC-001", "UOS-DOC-001"]',
                ),
                "INV-GATE-DUPLICATE",
            ),
            "malformed status": (
                lambda text: text.replace('"status": "experimental"', '"status": "passing"'),
                "INV-GATE-SCHEMA",
            ),
            "unknown mapped gate": (
                lambda text: text.replace(
                    '"next_hard_gate_id": "UOS-DOC-001"',
                    '"next_hard_gate_id": "UOS-DOC-999"',
                ),
                "INV-GATE-REFERENCE",
            ),
            "unknown target level": (
                lambda text: text.replace(
                    '"target_level": "T1_Independent_Language_Platform"',
                    '"target_level": "T9_Guessed"',
                ),
                "INV-GATE-SCHEMA",
            ),
            "unknown join gate": (
                lambda text: text.replace(
                    '"join_gate_ids": []',
                    '"join_gate_ids": ["UOS-DOC-999"]',
                ),
                "INV-GATE-JOIN",
            ),
            "unknown root field": (
                lambda text: text.replace(
                    '"gate_registry_version": 4,',
                    '"gate_registry_version": 4,\n  "unexpected": true,',
                ),
                "INV-GATE-SCHEMA",
            ),
            "unknown gate field": (
                lambda text: text.replace(
                    '"id": "UOS-DOC-001",',
                    '"id": "UOS-DOC-001",\n      "unexpected": true,',
                ),
                "INV-GATE-SCHEMA",
            ),
            "unknown domain mapping field": (
                lambda text: text.replace(
                    '"next_hard_gate_id": "UOS-DOC-001"',
                    '"next_hard_gate_id": "UOS-DOC-001",\n        "unexpected": true',
                ),
                "INV-GATE-SCHEMA",
            ),
            "unknown source mapping field": (
                lambda text: text.replace(
                    '"relationship": "Defines the fixture documentation boundary."',
                    '"unexpected": true,\n      '
                    '"relationship": "Defines the fixture documentation boundary."',
                ),
                "INV-GATE-SCHEMA",
            ),
            "unused naming prefix": (
                lambda text: text.replace(
                    '"UOS-DOC": "documentation gates"',
                    '"UOS-DOC": "documentation gates", '
                    '"UOS-UNUSED": "stale naming entry"',
                ),
                "INV-GATE-ID",
            ),
        }
        for label, (mutate, expected_code) in mutations.items():
            with self.subTest(label=label), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                _write_adapter_fixture(root)
                registry = root / "docs/universeos/gate_registry.md"
                registry.write_text(mutate(registry.read_text(encoding="utf-8")), encoding="utf-8")
                inventory = discover_source_inventory(root, _revision(clean=False))
                with self.assertRaises(InventoryError) as captured:
                    adapt_repository_evidence(root, inventory)
                self.assertEqual(captured.exception.code, expected_code)

    def test_adapter_rejects_content_drift_after_inventory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            inventory = discover_source_inventory(root, _revision(clean=False))
            registry = root / "docs/universeos/gate_registry.md"
            registry.write_text(registry.read_text(encoding="utf-8") + "\nchanged\n", encoding="utf-8")
            with self.assertRaises(InventoryError) as captured:
                adapt_repository_evidence(root, inventory)
        self.assertEqual(captured.exception.code, "INV-ADAPTER-CONTENT-DRIFT")

    def test_current_evidence_bindings_fail_closed(self) -> None:
        def duplicate_binding(document) -> None:
            document["current_evidence_bindings"].append(
                dict(document["current_evidence_bindings"][0])
            )

        mutations = {
            "non-experimental status": (
                lambda document: document["current_evidence_bindings"][
                    0
                ].__setitem__("status", "Repo_Preview"),
                "INV-GATE-SCHEMA",
            ),
            "non-direct kind": (
                lambda document: document["current_evidence_bindings"][
                    0
                ].__setitem__("kind", "Specification"),
                "INV-GATE-SCHEMA",
            ),
            "unknown capability": (
                lambda document: document["current_evidence_bindings"][0][
                    "capability_ids"
                ].__setitem__(0, "capability-missing"),
                "INV-GATE-REFERENCE",
            ),
            "unknown target level": (
                lambda document: document["current_evidence_bindings"][0][
                    "target_levels"
                ].__setitem__(0, "T9_Guessed"),
                "INV-GATE-SCHEMA",
            ),
            "document posing as source": (
                lambda document: document["current_evidence_bindings"][
                    0
                ].__setitem__(
                    "subject_id", "docs/universeos/architecture.md"
                ),
                "INV-GATE-REFERENCE",
            ),
            "unknown test case": (
                lambda document: document["current_evidence_bindings"][
                    1
                ].__setitem__("subject_id", "TST-999-missing"),
                "INV-GATE-REFERENCE",
            ),
            "artifact current binding": (
                lambda document: document["current_evidence_bindings"][
                    0
                ].__setitem__("kind", "Artifact"),
                "INV-GATE-SCHEMA",
            ),
            "duplicate binding": (
                duplicate_binding,
                "INV-GATE-DUPLICATE",
            ),
        }
        for label, (mutate, expected_code) in mutations.items():
            with self.subTest(label=label), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                _write_adapter_fixture(root)
                registry = root / "docs/universeos/gate_registry.md"
                registry.write_text(
                    _mutated_registry(mutate), encoding="utf-8"
                )
                inventory = discover_source_inventory(
                    root, _revision(clean=False)
                )
                with self.assertRaises(InventoryError) as captured:
                    adapt_repository_evidence(root, inventory)
                self.assertEqual(captured.exception.code, expected_code)

    def test_adapter_does_not_follow_manifest_replaced_by_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            _write_adapter_fixture(root)
            inventory = discover_source_inventory(root, _revision(clean=False))
            manifest = root / "tests/cases/test/TST-001-sample/case.toml"
            replacement = Path(outside) / "case.toml"
            replacement.write_bytes(manifest.read_bytes())
            manifest.unlink()
            try:
                manifest.symlink_to(replacement)
            except (NotImplementedError, OSError) as error:
                self.skipTest(f"symbolic links unavailable: {error}")
            with self.assertRaises(InventoryError) as captured:
                adapt_repository_evidence(root, inventory)
        self.assertEqual(captured.exception.code, "INV-ADAPTER-PATH")


class AdapterRepositoryDryRunTests(unittest.TestCase):
    def test_real_repository_adapter_dry_run_executes_no_commands(self) -> None:
        root = Path(__file__).resolve().parents[2]
        inventory = discover_source_inventory(root, _revision(clean=False))
        bundle = adapt_repository_evidence(root, inventory)

        self.assertEqual(bundle.gate_registry_version, 4)
        self.assertEqual(len(bundle.gates), 15)
        self.assertEqual(len(bundle.domain_gate_mappings), 151)
        self.assertIn(
            "TST-329-universeos-gate-registry-docs-contract",
            {case.case_id for case in bundle.cases},
        )
        self.assertIn(
            (".github/workflows/release.yml", "build-assets"),
            {(job.workflow_path, job.job_id) for job in bundle.workflow_jobs},
        )
        self.assertTrue(all(gate.execution_state is ExecutionState.NOT_RUN for gate in bundle.gates))
        self.assertTrue(all(case.execution_state is ExecutionState.NOT_RUN for case in bundle.cases))
        self.assertTrue(all(job.execution_state is ExecutionState.NOT_RUN for job in bundle.workflow_jobs))
        self.assertTrue(any(
            item.execution_state is ExecutionState.UNAVAILABLE
            for item in bundle.artifact_metadata
        ))
        self.assertTrue(any(
            entry.category is SourceCategory.RELEASE_WORKFLOW for entry in inventory
        ))


if __name__ == "__main__":
    unittest.main()
