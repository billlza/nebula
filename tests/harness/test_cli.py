from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

REPO_ROOT = Path(__file__).resolve().parents[2]
TESTS_ROOT = REPO_ROOT / "tests"


class FailOnSkipCliTests(unittest.TestCase):
    def _run(
        self,
        *outputs: str,
        fail_on_skip: bool = False,
        progress: bool = False,
        limit_writes: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        command = [
            sys.executable,
            "-W",
            "error",
            str(TESTS_ROOT / "run.py"),
            "--suite",
            "test",
            "--filter",
            "TST-267-*",
            "--binary",
            sys.executable,
            "--report",
            "json",
            *outputs,
        ]
        if limit_writes:
            # Limit only the child. Regular files fail on flush, pipes still work.
            command = [
                sys.executable,
                "-c",
                (
                    "import os, resource, signal, sys\n"
                    "signal.signal(signal.SIGXFSZ, signal.SIG_IGN)\n"
                    "resource.setrlimit(resource.RLIMIT_FSIZE, (32, 32))\n"
                    "os.execv(sys.executable, sys.argv[1:])"
                ),
                *command,
            ]
        if fail_on_skip:
            command.append("--fail-on-skip")
        if progress:
            command.append("--progress")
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
        self.assertNotIn("[case ", default.stderr)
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

    def test_progress_keeps_json_and_skip_exit_status_intact(self) -> None:
        result = self._run(fail_on_skip=True, progress=True)
        self.assertEqual(1, result.returncode, result.stderr)
        (case,) = json.loads(result.stdout)
        self.assertEqual("skipped", case["status"])
        name = json.dumps(case["id"])
        self.assertEqual(
            [
                f"[case 1/1] start {name}",
                f"[case 1/1] skipped {name} {case['duration_ms']}ms",
            ],
            result.stderr.splitlines(),
        )

    def test_blocked_file_does_not_hide_stdout_or_other_reports(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            raw = root / "report.json"
            raw.write_text("old report\n", encoding="utf-8")
            xml = root / "nested" / "report.xml"
            perf = root / "perf.json"
            result = self._run(
                "--text-out",
                folder,
                "--json-out",
                str(raw),
                "--junit-out",
                str(xml),
                "--perf-json-out",
                str(perf),
            )
            self.assertEqual(1, result.returncode, result.stderr)
            self.assertIn("--text-out", result.stderr)
            self.assertIn(repr(folder), result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            (case,) = json.loads(result.stdout)
            self.assertEqual("skipped", case["status"])
            self.assertEqual(result.stdout, raw.read_text(encoding="utf-8"))
            self.assertEqual("1", ElementTree.parse(xml).getroot().get("skipped"))
            summary = json.loads(perf.read_text(encoding="utf-8"))["summary"]
            self.assertEqual(1, summary["skipped"])
            self.assertCountEqual(os.listdir(root), (raw.name, xml.parent.name, perf.name))
            if os.name == "posix":
                for path in (raw, xml, perf):
                    self.assertEqual(0, path.stat().st_mode & 0o077)

    def test_read_only_report_stays_intact(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.json"
            target.write_bytes(b"old report\n")
            target.chmod(0o400)
            try:
                result = self._run("--json-out", str(target))
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertIn("--json-out", result.stderr)
                self.assertEqual(b"old report\n", target.read_bytes())
                self.assertEqual("skipped", json.loads(result.stdout)[0]["status"])
            finally:
                target.chmod(0o600)

    @unittest.skipUnless(os.name == "posix", "requires POSIX file size limits")
    def test_failed_writes_leave_previous_reports_and_no_partial_files(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            text = root / "report.txt"
            text.write_bytes(b"old report\n")
            result = self._run(
                "--text-out",
                str(text),
                "--json-out",
                str(root / "report.json"),
                limit_writes=True,
            )
            self.assertEqual(1, result.returncode, result.stderr)
            self.assertEqual(b"old report\n", text.read_bytes())
            self.assertEqual([text.name], os.listdir(root))
            self.assertIn("--text-out", result.stderr)
            self.assertIn("--json-out", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertNotIn("ResourceWarning", result.stderr)
            self.assertEqual("skipped", json.loads(result.stdout)[0]["status"])

    @unittest.skipUnless(os.name == "posix", "requires unprivileged symlinks")
    def test_report_does_not_follow_or_replace_a_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "target"
            target.write_bytes(b"unrelated\n")
            link = Path(folder) / "report.json"
            link.symlink_to(target)
            result = self._run("--json-out", str(link))
            self.assertEqual(1, result.returncode, result.stderr)
            self.assertIn("--json-out", result.stderr)
            self.assertTrue(link.is_symlink())
            self.assertEqual(b"unrelated\n", target.read_bytes())
            self.assertEqual("skipped", json.loads(result.stdout)[0]["status"])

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
                # Preparation validates and copies this input before checking
                # the missing root. Hosted Python may be group/world writable.
                # Use the same system shell the POSIX fixture requires.
                "/bin/sh",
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
                report = report_root / name
                self.assertTrue(report.is_file(), name)
                self.assertIn("missing-toolchain", report.read_text(encoding="utf-8"), name)


if __name__ == "__main__":
    unittest.main()
