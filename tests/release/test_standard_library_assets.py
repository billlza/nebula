"""Exercise the real CMake sync against a disposable library and build tree."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SYNC = Path(__file__).resolve().parents[2] / "cmake" / "SyncStandardLibrary.cmake"


class StandardLibraryAssetsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="nebula std ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "std"
        self.stage = self.root / "generated/std"
        self.script = self.root / "cmake" / SYNC.name
        self.script.parent.mkdir()
        shutil.copyfile(SYNC, self.script)
        self.source.mkdir()
        (self.source / "stable.nb").write_bytes(b"one\n")
        (self.source / "retire.nb").write_bytes(b"retired\n")
        self.sync()

    def sync(self) -> None:
        subprocess.run(
            ["cmake", "-P", self.script], cwd=self.root, timeout=30, check=True
        )

    def expect_sync_error(self, diagnostic: str) -> None:
        result = subprocess.run(
            ["cmake", "-P", self.script],
            cwd=self.root,
            timeout=30,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(diagnostic, result.stderr)

    def test_noop_repair_same_size_edits_and_membership(self) -> None:
        stable = self.stage / "stable.nb"
        source = self.source / "stable.nb"
        os.utime(stable, (1_600_000_000, 1_600_000_000))
        expected = stable.stat()
        (self.source / "retire.nb").unlink()
        (self.source / "nested").mkdir()
        (self.source / "nested/new.nb").write_bytes(b"new\n")
        self.sync()
        self.assertFalse((self.stage / "retire.nb").exists())
        self.assertEqual(b"new\n", (self.stage / "nested/new.nb").read_bytes())
        self.assertEqual(expected.st_ino, stable.stat().st_ino)
        self.assertEqual(expected.st_mtime_ns, stable.stat().st_mtime_ns)
        self.assertEqual(expected.st_ctime_ns, stable.stat().st_ctime_ns)
        source.write_bytes(b"two\n")
        os.utime(source, ns=(expected.st_atime_ns, expected.st_mtime_ns))
        self.sync()
        self.assertEqual(b"two\n", stable.read_bytes())
        stable.unlink()
        self.sync()
        self.assertEqual(b"two\n", stable.read_bytes())

    def test_missing_source_fails_without_removing_last_snapshot(self) -> None:
        self.source.rename(self.root / "offline")
        self.expect_sync_error("No standard library modules")
        self.assertEqual(b"one\n", (self.stage / "stable.nb").read_bytes())

    def test_staging_conflicts_are_reported_without_writing_through_them(self) -> None:
        target = self.stage / "stable.nb"
        target.unlink()
        target.mkdir()
        sentinel = target / "other"
        sentinel.write_bytes(b"keep")
        self.expect_sync_error("Expected a file")
        self.assertEqual(b"keep", sentinel.read_bytes())
        if os.name != "nt":
            link = self.stage / "alias.nb"
            link.symlink_to(sentinel)
            self.expect_sync_error("Unexpected link")
            self.assertEqual(b"keep", sentinel.read_bytes())
