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
        helper = SYNC.with_name("StableBuildInput.cmake")
        shutil.copyfile(helper, self.script.with_name(helper.name))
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

    def test_header_reconfigure_preserves_identity_and_tracks_input_changes(
        self,
    ) -> None:
        build = self.root / "build"
        header = self.root / "source.hpp"
        template = self.root / "version.hpp.in"
        header.write_bytes(b"one\n")
        template.write_bytes(b"version=@VERSION@\n")
        (self.root / "CMakeLists.txt").write_text(
            """cmake_minimum_required(VERSION 3.20)
project(StableInputs NONE)
include(cmake/StableBuildInput.cmake)
nebula_copy_build_input("${CMAKE_CURRENT_SOURCE_DIR}/source.hpp" "${CMAKE_CURRENT_BINARY_DIR}/source.hpp")
nebula_configure_header("${CMAKE_CURRENT_SOURCE_DIR}/version.hpp.in" "${CMAKE_CURRENT_BINARY_DIR}/version.hpp")
add_custom_target(consumer ALL COMMAND "${CMAKE_COMMAND}" -E echo "configured" VERBATIM)
""",
            encoding="utf-8",
        )

        def configure(version: int) -> None:
            subprocess.run(
                ["cmake", "-S", self.root, "-B", build, f"-DVERSION={version}"],
                check=True,
                timeout=30,
            )

        configure(1)
        staged = build / "source.hpp"
        rendered = build / "version.hpp"
        original = [path.stat().st_ctime_ns for path in (staged, rendered)]
        configure(1)
        self.assertEqual(
            original, [path.stat().st_ctime_ns for path in (staged, rendered)]
        )
        self.assertEqual(b"version=1", rendered.read_bytes().strip())
        header.write_bytes(b"two\n")
        subprocess.run(["cmake", "--build", build], check=True, timeout=30)
        self.assertEqual(b"two\n", staged.read_bytes())
        configure(2)
        self.assertEqual(b"version=2", rendered.read_bytes().strip())
        staged.unlink()
        subprocess.run(["cmake", "--build", build], check=True, timeout=30)
        self.assertEqual(header.read_bytes(), staged.read_bytes())
