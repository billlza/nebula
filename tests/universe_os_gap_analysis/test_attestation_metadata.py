"""Inventory and adapter coverage for local release attestation metadata."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from tests.universe_os_gap_analysis.test_adapters import _write_adapter_fixture
from tests.universe_os_gap_analysis.test_inventory import _revision
from tools.universe_os_gap_analysis.adapter_io import InventoriedSourceReader
from tools.universe_os_gap_analysis.adapters import adapt_repository_evidence
from tools.universe_os_gap_analysis.inventory import (
    InventoryError,
    classify_source_path,
    discover_source_inventory,
)
from tools.universe_os_gap_analysis.models import ExecutionState, SourceCategory
from tools.universe_os_gap_analysis.serialization import stable_json_bytes

_BUNDLE = "artifacts/dist/example.provenance.intoto.jsonl"


class AttestationMetadataTests(unittest.TestCase):
    def test_only_attestation_bundles_are_added_to_artifact_inventory(self) -> None:
        self.assertIs(classify_source_path(_BUNDLE), SourceCategory.ARTIFACT)
        self.assertIs(classify_source_path(_BUNDLE.upper()), SourceCategory.ARTIFACT)
        self.assertIs(
            classify_source_path("artifacts/README.intoto.jsonl"),
            SourceCategory.ARTIFACT,
        )
        for unrelated in (
            "artifacts/history.jsonl",
            "example.intoto.jsonl",
            _BUNDLE + ".tmp",
        ):
            with self.subTest(path=unrelated):
                self.assertIsNone(classify_source_path(unrelated))

    def test_collects_top_level_fields_without_claiming_verification(self) -> None:
        # U+2028 and U+0085 are valid within JSON strings, not record separators.
        payload = (
            '{"kind":"a\u2028b\u0085c","subject":{"hash":"value"}}\r\n'
            '{"subject":[],"signature":"private value"}\n'
            "{}"
        ).encode()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            path = root / _BUNDLE
            path.parent.mkdir(parents=True)
            path.write_bytes(payload)
            inventory = discover_source_inventory(root, _revision(clean=False))
            entries = {str(entry.path): entry for entry in inventory}
            self.assertIn(_BUNDLE, tuple(entries))
            entry = entries[_BUNDLE]
            self.assertEqual(entry.content_hash, hashlib.sha256(payload).hexdigest())
            self.assertCountEqual(
                entry.stable_anchors,
                (
                    f"File:{_BUNDLE}",
                    "ArtifactMetadataKey:kind",
                    "ArtifactMetadataKey:signature",
                    "ArtifactMetadataKey:subject",
                ),
            )
            result = adapt_repository_evidence(root, inventory)
            records = [
                item for item in result.artifact_metadata if item.source_path == _BUNDLE
            ]
            self.assertEqual(len(records), 1)
            record = records[0]
            self.assertEqual(record.metadata_kind, "InTotoAttestationBundle")
            self.assertEqual(record.fields, ("kind", "signature", "subject"))
            self.assertIs(record.execution_state, ExecutionState.NOT_RUN)
            self.assertNotIn("private value", repr(record))
            path.write_bytes(payload + b"\n{}")
            with self.assertRaises(InventoryError) as captured:
                InventoriedSourceReader(root).read(entry)
            self.assertEqual(captured.exception.code, "INV-ADAPTER-CONTENT-DRIFT")

    def test_rejects_wrong_types_and_malformed_lines_without_partial_records(
        self,
    ) -> None:
        bad_lines = (
            (rb'{"\ud800":1}', "PARSE"),
            (rb'{"x":["\uDFFF"]}', "PARSE"),
            (b"[]", "SCHEMA"),
            (b"null", "SCHEMA"),
            (b"\xff", "DECODE"),
            (b'{"data":{"id":1,"id":2}}', "PARSE"),
            (b'{"n":NaN}', "PARSE"),
            (b'{"n":1e9999}', "PARSE"),
            (b'{"a":1}\r{"b":2}', "PARSE"),
            (b"", "PARSE"),
            (b" \t", "PARSE"),
            (b"[" * 5000 + b"]" * 4999, "PARSE"),
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / _BUNDLE
            path.parent.mkdir(parents=True)
            for line, kind in bad_lines:
                with self.subTest(prefix=line[:20], kind=kind):
                    path.write_bytes(b'{"valid":true}\n' + line + b"\n{}\n")
                    with self.assertRaises(InventoryError) as captured:
                        discover_source_inventory(
                            root, _revision(clean=False), required_categories=()
                        )
                    self.assertEqual(
                        captured.exception.code, f"INV-ARTIFACT-METADATA-{kind}"
                    )
                    self.assertEqual(captured.exception.path, _BUNDLE)
                    self.assertEqual(
                        captured.exception.operation, "parse-attestation-line-2"
                    )

    def test_valid_pairs_and_escaped_backslashes_survive_utf8_serialization(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / _BUNDLE
            path.parent.mkdir(parents=True)
            path.write_bytes(rb'{"\uD83D\uDE80": 1, "\\udfff": 2}')
            (entry,) = discover_source_inventory(
                root, _revision(clean=False), required_categories=()
            )
            self.assertIn("ArtifactMetadataKey:\U0001f680", entry.stable_anchors)
            self.assertIn(r"ArtifactMetadataKey:\udfff", entry.stable_anchors)
            self.assertIn(b"\xf0\x9f\x9a\x80", stable_json_bytes(entry))

    def test_empty_file_is_not_an_empty_object(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / _BUNDLE
            path.parent.mkdir(parents=True)
            path.write_bytes(b"")
            with self.assertRaises(InventoryError) as captured:
                discover_source_inventory(
                    root, _revision(clean=False), required_categories=()
                )
            self.assertEqual(captured.exception.code, "INV-ARTIFACT-METADATA-SCHEMA")
            path.write_bytes(b"{}\n")
            (entry,) = discover_source_inventory(
                root, _revision(clean=False), required_categories=()
            )
            self.assertEqual(entry.stable_anchors, (f"File:{_BUNDLE}",))

    def test_single_json_inventory_rejects_ambiguous_or_non_finite_metadata(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "artifacts/example.intoto.json"
            path.parent.mkdir()
            for invalid in (
                b'{"kind":"before","kind":"after"}',
                rb'{"kind":"\ud800"}',
                rb'{"\udfff":"member"}',
                b'{"claim":Infinity}',
                b'{"claim":1e9999}',
                b'{"claim":' + b"[" * 5000 + b"]" * 4999 + b"}",
            ):
                with self.subTest(prefix=invalid[:24]):
                    path.write_bytes(invalid)
                    with self.assertRaises(InventoryError) as captured:
                        discover_source_inventory(
                            root, _revision(clean=False), required_categories=()
                        )
                    self.assertEqual(captured.exception.code, "INV-ARTIFACT-METADATA")
                    self.assertEqual(
                        captured.exception.path, "artifacts/example.intoto.json"
                    )
