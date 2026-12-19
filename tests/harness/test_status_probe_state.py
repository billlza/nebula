"""Cross-process state must be readable from the first published name."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from tests.fixtures import process_probe_checks as checks


class ProbeStateTests(unittest.TestCase):
    def test_replacement_leaves_the_previous_record_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "domain.txt"
            previous = root / "previous.txt"
            checks.publish_state(path, '{"child_pid":1}')
            previous.hardlink_to(path)
            checks.publish_state(path, '{"child_pid":2}')
            self.assertEqual(json.loads(previous.read_bytes()), {"child_pid": 1})
            self.assertEqual(json.loads(path.read_bytes()), {"child_pid": 2})
            # On MSYS2, iterdir() can return paths with mixed separators.
            self.assertCountEqual(os.listdir(root), (path.name, previous.name))

    def test_failed_replacement_reports_error_and_removes_staging_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root / "domain.txt"
            destination.mkdir()
            with self.assertRaises(OSError):
                checks.publish_state(destination, '{"child_pid":3}')
            self.assertTrue(destination.is_dir())
            self.assertEqual(os.listdir(root), [destination.name])

    def test_only_complete_heartbeat_values_count_as_stopped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "heartbeat.txt"
            for text in ("", "-1", "1\n", "１２", "x"):
                with self.subTest(text=text):
                    path.write_text(text, encoding="utf-8")
                    with self.assertRaisesRegex(RuntimeError, "complete heartbeat"):
                        checks.assert_stable_heartbeat(path, 0.0)
            for text in ("0", "5235"):
                with self.subTest(text=text):
                    checks.publish_state(path, text)
                    checks.assert_stable_heartbeat(path, 0.0)
