"""Check the shared service workspace driver against real child processes."""

from __future__ import annotations

import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from local_ops_ui_workspace import copy_local_ops_console_ui
from workspace_command import WorkspaceCommandTimeout, nebula


class LocalOpsWorkspaceTests(unittest.TestCase):
    def test_ui_dependency_round_trips_non_ascii_checkout_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "工程 🪐"
            example = repo / "examples" / "local_ops_console_ui"
            example.mkdir(parents=True)
            (example / "nebula.toml").write_text(
                '[dependencies]\nui = { path = "../../official/nebula-ui" }\n',
                encoding="utf-8",
            )
            package = repo / "official" / "nebula-ui"
            package.mkdir(parents=True)
            result = copy_local_ops_console_ui(repo, Path(tmp) / "sample")
            text = (result / "nebula.toml").read_text(encoding="utf-8")
            self.assertIn("工程 🪐", text)
            self.assertEqual(
                tomllib.loads(text)["dependencies"]["ui"]["path"],
                str(package.resolve(strict=True)),
            )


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
