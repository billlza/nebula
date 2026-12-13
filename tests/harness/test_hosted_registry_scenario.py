from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_LIB = REPO_ROOT / "tests" / "lib"
sys.path.insert(0, str(TEST_LIB))

import hosted_registry_scenario as scenario
import release_control_plane_workspace as workspace
import service_probe


class _FinishedProcess:
    containment_complete = True
    returncode = 0


class HostedRegistryReadinessTests(unittest.TestCase):
    def launch(self, base: Path, port_file: Path):
        process, output = service_probe.start_process(
            [
                sys.executable,
                str(REPO_ROOT / "tooling" / "registry" / "server.py"),
                "serve",
                "--root",
                str(base / "registry"),
                "--host",
                "127.0.0.1",
                "--port",
                "0",
                "--port-file",
                str(port_file),
                "--announce-ready",
            ],
            "registry_listening",
            env={**os.environ, "NEBULA_REGISTRY_TOKEN": "readiness-test"},
        )
        self.addCleanup(service_probe.terminate_process, process, output)
        return process, output

    def test_port_record_and_live_service_must_match_announcement(self) -> None:
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        port_file = base / "server.port"
        process, output = self.launch(base, port_file)
        port = scenario.wait_for_server(port_file, process, output)
        self.assertEqual(output.monitor.payload(), {"event": "registry_listening", "port": port})
        self.assertEqual(port_file.read_bytes(), str(port).encode("ascii"))
        port_file.write_bytes(str(port).encode("ascii") + b"0")
        with self.assertRaisesRegex(scenario.HostedRegistryScenarioError, "does not match"):
            scenario.wait_for_server(port_file, process, output)
        port_file.unlink()
        with self.assertRaises(FileNotFoundError):
            scenario.wait_for_server(port_file, process, output)

    def test_failed_publication_cannot_announce_a_port(self) -> None:
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        port_file = base / "server.port"
        port_file.mkdir()
        process, output = self.launch(base, port_file)
        with self.assertRaisesRegex(scenario.HostedRegistryScenarioError, "before readiness"):
            scenario.wait_for_server(port_file, process, output)
        self.assertIsNone(output.monitor.payload())
        self.assertTrue(port_file.is_dir())


class HostedRegistryScenarioCleanupTests(unittest.TestCase):
    def test_service_cleanup_failure_returns_false_with_primary_note(self) -> None:
        cleanup_succeeded = None
        cleanup_error = service_probe.ServiceProbeCleanupError(
            "injected drain failure", stdout="cleanup-out\n", stderr="cleanup-err\n"
        )
        captured = io.StringIO()
        with (
            mock.patch.object(
                service_probe, "finish_process_output", side_effect=cleanup_error
            ),
            contextlib.redirect_stdout(captured),
        ):
            try:
                try:
                    raise RuntimeError("primary failure")
                finally:
                    cleanup_succeeded = service_probe.terminate_process(
                        object(), object()
                    )
            except RuntimeError as raised:
                notes = getattr(raised, "__notes__", [])
                self.assertEqual(str(raised), "primary failure")
                self.assertTrue(any("injected drain failure" in note for note in notes))
            else:
                self.fail("cleanup masked the primary failure")
        self.assertFalse(cleanup_succeeded)

    def test_workspace_cleanup_wrapper_reports_annotated_failure(self) -> None:
        cleanup_succeeded = None
        cleanup_error = workspace.ServiceTerminationError(
            "injected workspace cleanup failure", stdout="out\n", stderr="err\n"
        )
        captured_stdout = io.StringIO()
        captured_stderr = io.StringIO()
        with (
            mock.patch.object(
                workspace, "_terminate_process_impl", return_value=cleanup_error
            ),
            contextlib.redirect_stdout(captured_stdout),
            contextlib.redirect_stderr(captured_stderr),
        ):
            try:
                try:
                    raise RuntimeError("workspace primary failure")
                finally:
                    cleanup_succeeded = workspace.terminate_process(object(), object())
            except RuntimeError as raised:
                notes = getattr(raised, "__notes__", [])
                self.assertEqual(str(raised), "workspace primary failure")
                self.assertTrue(
                    any("injected workspace cleanup failure" in note for note in notes)
                )
            else:
                self.fail("workspace cleanup masked the primary failure")
        self.assertFalse(cleanup_succeeded)

    def test_cleanup_failure_preserves_primary_and_forbids_success_marker(self) -> None:
        process = _FinishedProcess()
        output = object()

        def annotated_cleanup(*_args: object) -> bool:
            active = sys.exception()
            self.assertIsNotNone(active)
            active.add_note("service cleanup failed: injected drain failure")
            return False

        with tempfile.TemporaryDirectory() as directory:
            stdout = io.StringIO()
            with (
                mock.patch.dict(os.environ, {"NEBULA_REPO_ROOT": str(REPO_ROOT)}),
                mock.patch.object(
                    scenario, "start_process", return_value=(process, output)
                ),
                mock.patch.object(scenario, "wait_for_server", return_value=49152),
                mock.patch.object(
                    scenario, "terminate_process", side_effect=annotated_cleanup
                ),
                contextlib.redirect_stdout(stdout),
                self.assertRaisesRegex(
                    scenario.HostedRegistryScenarioError,
                    "intentional failure after registry readiness",
                ) as raised,
            ):
                scenario.run_scenario(
                    "cleanup-failure", Path(sys.executable), Path(directory)
                )

        notes = getattr(raised.exception, "__notes__", [])
        self.assertIn("service cleanup failed: injected drain failure", notes)
        self.assertNotIn("registry-service-cleanup-ok", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
