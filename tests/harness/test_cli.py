from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
TESTS_ROOT = REPO_ROOT / "tests"


class FailOnSkipCliTests(unittest.TestCase):
    def _run(self, *, fail_on_skip: bool) -> subprocess.CompletedProcess[str]:
        command = [
            sys.executable,
            str(TESTS_ROOT / "run.py"),
            "--suite",
            "test",
            "--filter",
            "TST-267-*",
            "--binary",
            sys.executable,
            "--report",
            "json",
        ]
        if fail_on_skip:
            command.append("--fail-on-skip")
        environment = os.environ.copy()
        environment.pop("NEBULA_TEST_POSTGRES_DSN", None)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            command,
            cwd=REPO_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def test_fail_on_skip_is_opt_in_and_does_not_change_status(self) -> None:
        default = self._run(fail_on_skip=False)
        self.assertEqual(0, default.returncode, default.stderr)
        default_payload = json.loads(default.stdout)
        self.assertEqual("skipped", default_payload[0]["status"])
        self.assertTrue(default_payload[0]["skip_reason"])

        gating = self._run(fail_on_skip=True)
        self.assertEqual(1, gating.returncode, gating.stderr)
        gating_payload = json.loads(gating.stdout)
        self.assertEqual("skipped", gating_payload[0]["status"])
        self.assertEqual(
            default_payload[0]["skip_reason"],
            gating_payload[0]["skip_reason"],
        )

    def test_nonpositive_global_timeout_is_rejected_before_execution(self) -> None:
        for timeout in ("0", "-1"):
            with self.subTest(timeout=timeout):
                result = subprocess.run(
                    [
                        sys.executable,
                        str(TESTS_ROOT / "run.py"),
                        "--timeout",
                        timeout,
                        "--binary",
                        sys.executable,
                    ],
                    cwd=REPO_ROOT,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(2, result.returncode)
                self.assertIn("--timeout must be greater than zero", result.stderr)

    @unittest.skipIf(os.name == "nt", "POSIX freestanding fixture is not used on Windows")
    def test_freestanding_fixture_failure_writes_all_requested_reports(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-fixture-report-") as temp_dir:
            report_root = Path(temp_dir)
            environment = os.environ.copy()
            environment["NEBULA_FREESTANDING_TOOLCHAIN_ROOT"] = str(
                report_root / "missing-toolchain"
            )
            command = [
                sys.executable,
                str(TESTS_ROOT / "run.py"),
                "--suite",
                "build",
                "--filter",
                "BLD-017-*",
                "--binary",
                sys.executable,
                "--report",
                "json",
                "--text-out",
                str(report_root / "report.txt"),
                "--json-out",
                str(report_root / "report.json"),
                "--junit-out",
                str(report_root / "report.xml"),
            ]
            result = subprocess.run(
                command,
                cwd=REPO_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )

            self.assertEqual(1, result.returncode, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(1, len(payload))
            self.assertEqual("infrastructure_error", payload[0]["status"])
            self.assertIn("missing-toolchain", payload[0]["infrastructure_error"])
            for name in ("report.txt", "report.json", "report.xml"):
                self.assertTrue((report_root / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
