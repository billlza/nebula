"""Check the shared service workspace driver against real child processes."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from workspace_command import WorkspaceCommandTimeout, nebula


class WorkspaceCommandTests(unittest.TestCase):
    def test_retains_return_code_and_separate_output_on_failure(self) -> None:
        with tempfile.TemporaryDirectory(prefix="workspace command ") as temp:
            result = nebula(
                sys.executable,
                "-I",
                "-c",
                "import sys; print(sys.argv[1]); print('error', file=sys.stderr); sys.exit(13)",
                "argument with spaces",
                cwd=Path(temp),
                timeout_sec=10.0,
            )
        self.assertEqual(result.returncode, 13)
        self.assertEqual(result.stdout.splitlines(), ["argument with spaces"])
        self.assertEqual(result.stderr.splitlines(), ["error"])

    def test_timeout_is_distinct_from_a_child_failure(self) -> None:
        with self.assertRaises(WorkspaceCommandTimeout):
            nebula(
                sys.executable,
                "-I",
                "-c",
                "import time; time.sleep(60)",
                timeout_sec=0.5,
            )


if __name__ == "__main__":
    unittest.main()
