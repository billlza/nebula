from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path

from tests.lib.fs_sandbox import cleanup_case_sandbox, make_case_sandbox
from tests.lib.private_test_files import check_file_acl


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


class CaseSandboxPermissionTests(unittest.TestCase):
    def test_cleanup_preserves_other_links_to_readonly_git_objects(self) -> None:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(cleanup_case_sandbox, root)
        original = root / "original"
        original.write_bytes(b"git object")
        checkout = root / "checkout"
        objects = checkout / ".git" / "objects" / "ab"
        objects.mkdir(parents=True)
        link = objects / "cd"
        link.hardlink_to(original)
        original.chmod(stat.S_IREAD)
        before = original.stat()
        self.assertEqual(before.st_nlink, 2)

        cleanup_case_sandbox(checkout)
        self.assertFalse(checkout.exists())
        self.assertEqual(original.read_bytes(), b"git object")
        after = original.stat()
        self.assertEqual(after.st_nlink, 1)
        self.assertEqual(after.st_mode, before.st_mode)
        if os.name == "nt":
            self.assertTrue(before.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY)
            self.assertEqual(after.st_file_attributes, before.st_file_attributes)

    def test_cleanup_reports_missing_root(self) -> None:
        with (
            tempfile.TemporaryDirectory() as temporary,
            self.assertRaises(FileNotFoundError),
        ):
            cleanup_case_sandbox(Path(temporary) / "absent")

    if os.name == "nt":

        def test_cleanup_reports_sharing_conflicts_on_windows(self) -> None:
            root = Path(tempfile.mkdtemp())
            self.addCleanup(cleanup_case_sandbox, root)
            path = root / "in-use"
            path.write_bytes(b"busy")
            path.chmod(stat.S_IREAD)
            with path.open("rb") as reader:
                with self.assertRaises(PermissionError) as failure:
                    cleanup_case_sandbox(root)
                self.assertIn(failure.exception.winerror, (5, 32))
                self.assertTrue(path.exists())
                self.assertEqual(reader.read(), b"busy")

    def test_long_case_names_leave_space_for_nested_windows_sdk_paths(self) -> None:
        case = "TST-290-control-plane-installed-preview-platform-proof-smoke"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "fixtures").mkdir()
            first = make_case_sandbox(case, root)
            self.addCleanup(cleanup_case_sandbox, first)
            second = make_case_sandbox(case, root)
            self.addCleanup(cleanup_case_sandbox, second)
            self.assertNotEqual(first, second)
            for directory in (first, second):
                self.assertIn("TST-290", directory.name)
                if os.name == "nt":
                    self.assertLess(len(directory.name), 24)
                else:
                    self.assertIn(case, directory.name)

    def test_copied_fixtures_remove_shared_write_bits_without_losing_execute(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            tests_root = Path(temporary) / "tests"
            fixture_directory = tests_root / "fixtures" / "project"
            fixture_directory.mkdir(parents=True)
            source = fixture_directory / "source.cpp"
            source.write_text("int value = 1;\n", encoding="utf-8")
            executable = fixture_directory / ("tool.exe" if os.name == "nt" else "tool")
            executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

            (tests_root / "fixtures").chmod(0o775)
            fixture_directory.chmod(0o775)
            source.chmod(0o664)
            executable.chmod(0o775)

            sandbox = make_case_sandbox("permission-contract", tests_root)
            try:
                copied = sandbox / "fixtures" / "project"
                if os.name == "nt":
                    from tests.lib.private_test_files import require_controlled_path

                    for target in (
                        sandbox / "fixtures",
                        copied,
                        copied / source.name,
                        copied / executable.name,
                    ):
                        require_controlled_path(target, private=False)
                    self.assertTrue(mode(copied / executable.name) & stat.S_IXUSR)
                    self.assertFalse(mode(copied / source.name) & stat.S_IXUSR)
                else:
                    self.assertEqual(mode(sandbox / "fixtures"), 0o755)
                    self.assertEqual(mode(copied), 0o755)
                    self.assertEqual(mode(copied / "source.cpp"), 0o644)
                    self.assertEqual(mode(copied / "tool"), 0o755)
            finally:
                cleanup_case_sandbox(sandbox)

    def test_windows_file_acl_distinguishes_fixture_and_private_data(self) -> None:
        owner = "O:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;OW)"
        check_file_acl(owner, private=True)
        check_file_acl(owner + "(A;;FRFX;;;WD)", private=False)
        with self.assertRaises(PermissionError):
            check_file_acl(owner + "(A;;FRFX;;;WD)", private=True)
        for invalid in (
            "",
            "O:BAD:",
            "O:WDD:(A;;FA;;;WD)",
            "O:BAD:(A;IO;FA;;;BA)",
            "O:BAD:(A;;FA;;;SY)",
            owner + "(A;;FA;;;WD)",
            owner + "(A;;FW;;;BU)",
            owner + "(A;;0x1200af;;;WD)",
        ):
            for private in (True, False):
                with (
                    self.subTest(invalid=invalid, private=private),
                    self.assertRaises(PermissionError),
                ):
                    check_file_acl(invalid, private=private)


if __name__ == "__main__":
    unittest.main()
