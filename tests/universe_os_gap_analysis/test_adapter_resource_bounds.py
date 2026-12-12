"""Resource-bound checks for hash-bound repository adapter reads."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.universe_os_gap_analysis.test_inventory import _revision
from tools.universe_os_gap_analysis.adapter_io import InventoriedSourceReader
from tools.universe_os_gap_analysis.inventory import (
    MAX_ADAPTER_BYTES,
    InventoryError,
    discover_source_inventory,
)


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

            with mock.patch(
                "tools.universe_os_gap_analysis.adapter_io.os.read",
                return_value=b"x" * (MAX_ADAPTER_BYTES + 1),
            ):
                with self.assertRaises(InventoryError) as captured:
                    reader.read(entry)

        self.assertEqual(
            captured.exception.code,
            "INV-ADAPTER-SOURCE-TOO-LARGE",
        )
        self.assertIn("grew beyond", captured.exception.message)


if __name__ == "__main__":
    unittest.main()
