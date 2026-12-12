"""Public-facade compatibility tests for the split repository adapter."""

from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import fields, is_dataclass
from enum import Enum
from pathlib import Path

from tests.universe_os_gap_analysis.test_adapters import _write_adapter_fixture
from tests.universe_os_gap_analysis.test_inventory import _revision
from tools.universe_os_gap_analysis import (
    AdapterBundle as PackageAdapterBundle,
    CaseManifest as PackageCaseManifest,
    MetadataRecord as PackageMetadataRecord,
    RepositoryEvidenceAdapter as PackageRepositoryEvidenceAdapter,
    WorkflowArtifactDefinition as PackageWorkflowArtifactDefinition,
    WorkflowJobDefinition as PackageWorkflowJobDefinition,
    adapt_repository_evidence as package_adapt_repository_evidence,
)
from tools.universe_os_gap_analysis.adapters import (
    AdapterBundle,
    CaseManifest,
    MetadataRecord,
    RepositoryEvidenceAdapter,
    WorkflowArtifactDefinition,
    WorkflowJobDefinition,
    adapt_repository_evidence,
)
from tools.universe_os_gap_analysis.inventory import (
    InventoryError,
    discover_source_inventory,
)


def _serializable_shape(value: object) -> object:
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: _serializable_shape(getattr(value, field.name))
            for field in fields(value)
        }
    if isinstance(value, tuple):
        return [_serializable_shape(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _serializable_shape(item) for key, item in value.items()}
    return value


class AdapterFacadeCompatibilityTests(unittest.TestCase):
    def test_package_and_module_keep_the_same_public_facade(self) -> None:
        self.assertIs(PackageAdapterBundle, AdapterBundle)
        self.assertIs(PackageCaseManifest, CaseManifest)
        self.assertIs(PackageMetadataRecord, MetadataRecord)
        self.assertIs(PackageRepositoryEvidenceAdapter, RepositoryEvidenceAdapter)
        self.assertIs(
            PackageWorkflowArtifactDefinition,
            WorkflowArtifactDefinition,
        )
        self.assertIs(PackageWorkflowJobDefinition, WorkflowJobDefinition)
        self.assertIs(
            package_adapt_repository_evidence,
            adapt_repository_evidence,
        )

    def test_function_and_class_facades_return_equal_serializable_bundles(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            inventory = discover_source_inventory(root, _revision(clean=False))

            function_bundle = adapt_repository_evidence(root, inventory)
            class_bundle = RepositoryEvidenceAdapter().adapt(root, inventory)

        self.assertIsInstance(function_bundle, AdapterBundle)
        self.assertEqual(function_bundle, class_bundle)
        function_shape = _serializable_shape(function_bundle)
        class_shape = _serializable_shape(class_bundle)
        self.assertEqual(
            json.dumps(function_shape, sort_keys=True, separators=(",", ":")),
            json.dumps(class_shape, sort_keys=True, separators=(",", ":")),
        )
        self.assertEqual(
            [field.name for field in fields(AdapterBundle)],
            [
                "gate_registry_version",
                "gates",
                "domain_gate_mappings",
                "source_mappings",
                "current_evidence_bindings",
                "cases",
                "workflow_jobs",
                "release_metadata",
                "artifact_metadata",
            ],
        )


class AdapterFacadeErrorTests(unittest.TestCase):
    def test_case_error_retains_code_operation_and_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            relative = "tests/cases/test/TST-001-sample/case.toml"
            case_path = root / relative
            case_path.write_text(
                case_path.read_text(encoding="utf-8").replace(
                    'id = "TST-001-sample"', 'id = "BLD-001-sample"'
                ),
                encoding="utf-8",
            )
            inventory = discover_source_inventory(root, _revision(clean=False))
            with self.assertRaises(InventoryError) as captured:
                adapt_repository_evidence(root, inventory)

        self.assertEqual(captured.exception.code, "INV-CASE-ID")
        self.assertEqual(captured.exception.operation, "validate-case-id")
        self.assertEqual(captured.exception.path, relative)

    def test_workflow_error_retains_code_operation_and_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            relative = ".github/workflows/ci.yml"
            workflow_path = root / relative
            workflow_path.write_text(
                workflow_path.read_text(encoding="utf-8").replace(
                    "  build:\n", "  build:\n    needs: missing\n"
                ),
                encoding="utf-8",
            )
            inventory = discover_source_inventory(root, _revision(clean=False))
            with self.assertRaises(InventoryError) as captured:
                adapt_repository_evidence(root, inventory)

        self.assertEqual(captured.exception.code, "INV-WORKFLOW-REFERENCE")
        self.assertEqual(
            captured.exception.operation,
            "validate-workflow-dependencies",
        )
        self.assertEqual(captured.exception.path, relative)

    def test_release_manifest_error_retains_code_operation_and_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            relative = "artifacts/release-manifest.json"
            manifest_path = root / relative
            document = json.loads(manifest_path.read_text(encoding="utf-8"))
            document["backend_sdks"] = {}
            manifest_path.write_text(json.dumps(document), encoding="utf-8")
            inventory = discover_source_inventory(root, _revision(clean=False))
            with self.assertRaises(InventoryError) as captured:
                adapt_repository_evidence(root, inventory)

        self.assertEqual(captured.exception.code, "INV-RELEASE-METADATA-SCHEMA")
        self.assertEqual(captured.exception.operation, "validate-release-manifest")
        self.assertEqual(captured.exception.path, relative)


if __name__ == "__main__":
    unittest.main()
