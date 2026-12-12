from __future__ import annotations

import stat
import tempfile
import unittest
from pathlib import Path

from tests.lib.fs_sandbox import cleanup_case_sandbox, make_case_sandbox


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


class CaseSandboxPermissionTests(unittest.TestCase):
    def test_copied_fixtures_remove_shared_write_bits_without_losing_execute(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            tests_root = Path(temporary) / "tests"
            fixture_directory = tests_root / "fixtures" / "project"
            fixture_directory.mkdir(parents=True)
            source = fixture_directory / "source.cpp"
            source.write_text("int value = 1;\n", encoding="utf-8")
            executable = fixture_directory / "tool"
            executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

            (tests_root / "fixtures").chmod(0o775)
            fixture_directory.chmod(0o775)
            source.chmod(0o664)
            executable.chmod(0o775)

            sandbox = make_case_sandbox("permission-contract", tests_root)
            try:
                copied = sandbox / "fixtures" / "project"
                self.assertEqual(mode(sandbox / "fixtures"), 0o755)
                self.assertEqual(mode(copied), 0o755)
                self.assertEqual(mode(copied / "source.cpp"), 0o644)
                self.assertEqual(mode(copied / "tool"), 0o755)
            finally:
                cleanup_case_sandbox(sandbox)


if __name__ == "__main__":
    unittest.main()
