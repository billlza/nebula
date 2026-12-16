"""Resource-bound checks for hash-bound repository adapter reads."""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.universe_os_gap_analysis.test_inventory import _revision
from tools.universe_os_gap_analysis import final_validation_artifacts
from tools.universe_os_gap_analysis.adapter_io import InventoriedSourceReader
from tools.universe_os_gap_analysis.fingerprint import WorktreeFingerprintProvider
from tools.universe_os_gap_analysis.inventory import (
    MAX_ADAPTER_BYTES,
    InventoryError,
    discover_source_inventory,
)
from tools.universe_os_gap_analysis.models import SourceInventoryEntry
from tools.universe_os_gap_analysis.revision import RevisionBinder, RevisionBindingError


class SnapshotReadTests(unittest.TestCase):
    def test_version_read_stops_on_the_first_byte_beyond_the_opening_size(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            version = root / "VERSION"
            version.write_bytes(b"1.2.3\n")
            binder = RevisionBinder()
            read = os.read
            sizes: list[int] = []

            def append_and_read(descriptor: int, count: int) -> bytes:
                if not sizes:
                    with version.open("ab") as handle:
                        handle.write(b"x" * 4096)
                fragment = read(descriptor, min(count, 4))
                sizes.append(len(fragment))
                return fragment

            with mock.patch.object(os, "read", append_and_read), self.assertRaises(
                RevisionBindingError
            ) as caught:
                binder._read_version(root)

            self.assertEqual(caught.exception.code, "REV-VERSION-DRIFT")
            self.assertEqual(sizes, [4, 3])

    def test_growth_is_detected_after_at_most_one_excess_byte(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "growth.nb"
            original = b"module main\n"
            path.write_bytes(original)

            def inventory() -> tuple[SourceInventoryEntry, ...]:
                return discover_source_inventory(
                    root, _revision(clean=False), required_categories=()
                )

            (entry,) = inventory()
            reader = InventoriedSourceReader(root)
            provider = WorktreeFingerprintProvider()
            read = os.read
            sizes: list[int] = []

            def append_then_read(descriptor: int, count: int) -> bytes:
                if not sizes:
                    with path.open("ab") as stream:
                        stream.write(b"x" * 4096)
                block = read(descriptor, count)
                sizes.append(len(block))
                return block

            for name, operation, error, code in (
                (
                    "fingerprint",
                    lambda: provider._snapshot(root, (b"growth.nb",), frozenset()),
                    RevisionBindingError,
                    "REV-FINGERPRINT-DRIFT",
                ),
                ("inventory", inventory, InventoryError, "INV-CONTENT-DRIFT"),
                ("adapter", lambda: reader.read(entry), InventoryError, "INV-ADAPTER-CONTENT-DRIFT"),
                (
                    "artifact",
                    lambda: final_validation_artifacts._read_path(root, path.name),
                    OSError,
                    None,
                ),
            ):
                with self.subTest(reader=name):
                    path.write_bytes(original)
                    sizes.clear()
                    with (
                        mock.patch.object(os, "read", side_effect=append_then_read),
                        self.assertRaises(error) as captured,
                    ):
                        operation()
                    if isinstance(captured.exception, (InventoryError, RevisionBindingError)):
                        self.assertEqual(captured.exception.code, code)
                    else:
                        self.assertIn("changed while being read", str(captured.exception))
                    self.assertEqual(sum(sizes), len(original) + 1)

    def test_partial_reads_keep_the_whole_payload_and_hash(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "partial.nb"
            data = b"module main\nfn check() -> Void {}\n"
            path.write_bytes(data)
            read = os.read
            requests: list[int] = []

            def read_prefix(descriptor: int, count: int) -> bytes:
                requests.append(count)
                return read(descriptor, min(count, 3))

            with mock.patch.object(os, "read", side_effect=read_prefix):
                (entry,) = discover_source_inventory(
                    root, _revision(clean=False), required_categories=()
                )
                self.assertEqual(entry.content_hash, hashlib.sha256(data).hexdigest())
                self.assertEqual(InventoriedSourceReader(root).read(entry), data)
                self.assertEqual(final_validation_artifacts._read_path(root, path.name), data)

            self.assertGreater(len(requests), 3)
            self.assertEqual(max(requests), len(data) + 1)

    def test_exact_block_boundaries_and_empty_files_keep_their_digest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "chunks.nb"
            for length in (0, 262143, 262144, 262145, 524288):
                with self.subTest(length=length):
                    data = b"x" * length
                    path.write_bytes(data)
                    (entry,) = discover_source_inventory(
                        root, _revision(clean=False), required_categories=()
                    )
                    self.assertEqual(entry.content_hash, hashlib.sha256(data).hexdigest())
                    self.assertEqual(InventoriedSourceReader(root).read(entry), data)
                    self.assertEqual(final_validation_artifacts._read_path(root, path.name), data)

    def test_growth_above_size_limits_preserves_the_specific_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "size.nb"
            path.write_bytes(b"{}")
            (entry,) = discover_source_inventory(
                root, _revision(clean=False), required_categories=()
            )
            read = os.read

            def grow(descriptor: int, count: int) -> bytes:
                with path.open("r+b") as stream:
                    stream.truncate(final_validation_artifacts.MAX_FINAL_ARTIFACT_BYTES + 1)
                return read(descriptor, count)

            with (
                mock.patch.object(os, "read", side_effect=grow),
                self.assertRaises(InventoryError) as captured,
            ):
                InventoriedSourceReader(root).read(entry)
            self.assertEqual(captured.exception.code, "INV-ADAPTER-SOURCE-TOO-LARGE")
            self.assertIn("grew beyond", captured.exception.message)

            path.write_bytes(b"{}")
            with (
                mock.patch.object(os, "read", side_effect=grow),
                self.assertRaisesRegex(OSError, "artifact grew beyond"),
            ):
                final_validation_artifacts._read_path(root, path.name)


class AdapterResourceBoundTests(unittest.TestCase):
    def test_reader_accepts_the_exact_limit_and_rejects_one_byte_more(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_directory = root / "fixture"
            source_directory.mkdir()
            exact_path = source_directory / "exact.py"
            oversized_path = source_directory / "oversized.py"
            exact_payload = b"x" * MAX_ADAPTER_BYTES
            exact_path.write_bytes(exact_payload)
            oversized_path.write_bytes(exact_payload + b"x")

            inventory = discover_source_inventory(
                root,
                _revision(clean=False),
                required_categories=(),
            )
            by_path = {str(entry.path): entry for entry in inventory}
            reader = InventoriedSourceReader(root)

            self.assertEqual(
                reader.read(by_path["fixture/exact.py"]),
                exact_payload,
            )
            with self.assertRaises(InventoryError) as captured:
                reader.read(by_path["fixture/oversized.py"])

        self.assertEqual(
            captured.exception.code,
            "INV-ADAPTER-SOURCE-TOO-LARGE",
        )
        self.assertEqual(captured.exception.path, "fixture/oversized.py")

    def test_reader_stays_bounded_if_the_open_file_grows_during_read(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "growing.py"
            path.write_bytes(b"x")
            inventory = discover_source_inventory(
                root,
                _revision(clean=False),
                required_categories=(),
            )
            entry = next(item for item in inventory if str(item.path) == "growing.py")
            reader = InventoriedSourceReader(root)

            with (
                mock.patch(
                    "tools.universe_os_gap_analysis.adapter_io.os.read",
                    return_value=b"x" * (MAX_ADAPTER_BYTES + 1),
                ),
                self.assertRaises(InventoryError) as captured,
            ):
                reader.read(entry)

        self.assertEqual(
            captured.exception.code,
            "INV-ADAPTER-SOURCE-TOO-LARGE",
        )
        self.assertIn("grew beyond", captured.exception.message)


if __name__ == "__main__":
    unittest.main()
