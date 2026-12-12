from __future__ import annotations

import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from tests.lib import freestanding_toolchain_fixture as fixture


def _write_fake_binary(path: Path) -> None:
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o700)


@unittest.skipIf(os.name == "nt", "POSIX toolchain fixture is not used on Windows")
class FreestandingToolchainCopySecurityTests(unittest.TestCase):
    def test_copy_failure_reports_incomplete_destination_cleanup_failure(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-copy-") as temp_dir:
            source = Path(temp_dir) / "source"
            destination = Path(temp_dir) / "destination"
            _write_fake_binary(source)
            with (
                mock.patch.object(fixture.os, "fsync", side_effect=OSError("fsync failed")),
                mock.patch.object(Path, "unlink", side_effect=OSError("unlink failed")),
                self.assertRaisesRegex(
                    fixture.FreestandingToolchainFixtureError,
                    "fsync failed.*unlink failed",
                ),
            ):
                fixture._copy_executable(source, destination)

    def test_copy_cancellation_preserves_primary_exception_and_cleanup_note(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-cancel-") as temp_dir:
            source = Path(temp_dir) / "source"
            destination = Path(temp_dir) / "destination"
            _write_fake_binary(source)
            with (
                mock.patch.object(fixture.os, "fsync", side_effect=KeyboardInterrupt()),
                mock.patch.object(Path, "unlink", side_effect=OSError("unlink failed")),
                self.assertRaises(KeyboardInterrupt) as raised,
            ):
                fixture._copy_executable(source, destination)

        self.assertTrue(
            any(
                "unlink failed" in note
                for note in getattr(raised.exception, "__notes__", ())
            )
        )

    def test_copy_revalidates_replacement_on_open_descriptor(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-replace-") as temp_dir:
            root = Path(temp_dir)
            source = root / "source"
            replacement = root / "replacement"
            destination = root / "destination"
            _write_fake_binary(source)
            _write_fake_binary(replacement)
            replacement.chmod(0o770)
            original_validate = fixture.validate_executable_file

            def validate_then_replace(path: Path, role: str) -> Path:
                canonical = original_validate(path, role)
                source.unlink()
                replacement.replace(source)
                return canonical

            with (
                mock.patch.object(
                    fixture,
                    "validate_executable_file",
                    side_effect=validate_then_replace,
                ),
                self.assertRaisesRegex(
                    fixture.FreestandingToolchainFixtureError,
                    "must not be group/world writable",
                ),
            ):
                fixture._copy_executable(source, destination)

            self.assertFalse(destination.exists())

    def test_copy_rejects_fifo_replacement_without_blocking(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-fifo-") as temp_dir:
            root = Path(temp_dir)
            source = root / "source"
            destination = root / "destination"
            _write_fake_binary(source)
            original_validate = fixture.validate_executable_file

            def validate_then_replace(path: Path, role: str) -> Path:
                canonical = original_validate(path, role)
                source.unlink()
                os.mkfifo(source, mode=0o700)
                return canonical

            started = time.monotonic()
            with (
                mock.patch.object(
                    fixture,
                    "validate_executable_file",
                    side_effect=validate_then_replace,
                ),
                self.assertRaisesRegex(
                    fixture.FreestandingToolchainFixtureError,
                    "must be a regular file",
                ),
            ):
                fixture._copy_executable(source, destination)

            self.assertLess(time.monotonic() - started, 1.0)
            self.assertFalse(destination.exists())

    def test_copy_does_not_remove_preexisting_destination(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-existing-") as temp_dir:
            root = Path(temp_dir)
            source = root / "source"
            destination = root / "destination"
            _write_fake_binary(source)
            destination.write_bytes(b"preexisting\n")

            with self.assertRaises(FileExistsError):
                fixture._copy_executable(source, destination)

            self.assertEqual(b"preexisting\n", destination.read_bytes())


if __name__ == "__main__":
    unittest.main()
