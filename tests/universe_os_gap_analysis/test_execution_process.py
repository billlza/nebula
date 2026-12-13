"""Process-lifecycle, deadline, containment, and stream-capture regressions."""

from __future__ import annotations

import errno
import hashlib
import io
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tools.universe_os_gap_analysis import execution_process
from tools.universe_os_gap_analysis.execution import ExecutionOutcome
from tools.universe_os_gap_analysis.execution_stream_capture import _StreamCollector


class ExecutionProcessTests(unittest.TestCase):
    def test_close_failure_keeps_the_first_stream_error(self) -> None:
        class FailingClose(io.BytesIO):
            def close(self) -> None:
                super().close()
                raise OSError(errno.EIO, "failed to close output")

        for initial in (None, ValueError("failed to capture output")):
            with self.subTest(initial=initial):
                collector = _StreamCollector(FailingClose(), 32)
                collector.error = initial
                collector.close()
                self.assertTrue(collector.stream.closed)
                if initial is None:
                    self.assertIsInstance(collector.error, OSError)
                    self.assertIn("failed to close output", str(collector.error))
                else:
                    self.assertIs(collector.error, initial)
                    self.assertIn("failed to close output", initial.__notes__[0])

    def _run(
        self,
        root: Path,
        code: str,
        *,
        timeout: float = 2.0,
        limit: int = 1024 * 1024,
        terminate=execution_process.terminate_process,
    ):
        return execution_process.run_process(
            root,
            Path(sys.executable).resolve(),
            ("-c", code),
            dict(os.environ),
            timeout,
            limit,
            terminate,
        )

    def _assert_process_gone(self, process_id: int) -> None:
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            try:
                os.kill(process_id, 0)
            except ProcessLookupError:
                return
            time.sleep(0.01)
        try:
            os.kill(process_id, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.fail(f"process {process_id} remained after containment cleanup")

    @unittest.skipUnless(os.name == "posix", "POSIX pipe selection is required")
    def test_normal_exit_drains_both_streams_before_success(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = self._run(
                Path(directory),
                "import sys; print('out'); print('err', file=sys.stderr)",
            )

        outcome, exit_status, stdout, stderr, _ = result
        self.assertIs(outcome, ExecutionOutcome.SUCCEEDED)
        self.assertEqual(exit_status, 0)
        assert stdout is not None and stderr is not None
        self.assertEqual(stdout.stored, b"out\n")
        self.assertEqual(stderr.stored, b"err\n")
        self.assertIsNone(stdout.error)
        self.assertIsNone(stderr.error)

    @unittest.skipUnless(os.name == "posix", "POSIX process groups are required")
    def test_timeout_bounds_process_wait_and_output_drain(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            started = time.monotonic()
            result = self._run(
                Path(directory),
                "import os,time; print(os.getpid(), flush=True); time.sleep(10)",
                timeout=0.3,
            )
            elapsed = time.monotonic() - started

        outcome, _, stdout, _, detail = result
        self.assertIs(outcome, ExecutionOutcome.TIMED_OUT)
        self.assertLess(elapsed, 2.5)
        self.assertIn("0.3 second timeout", detail)
        assert stdout is not None
        self._assert_process_gone(int(stdout.stored.strip()))

    @unittest.skipUnless(os.name == "posix", "POSIX process groups are required")
    def test_exited_leader_with_pipe_holding_descendant_fails_fast(self) -> None:
        code = (
            "import subprocess,sys; "
            "child=subprocess.Popen([sys.executable,'-c',"
            "'import time; time.sleep(10)']); "
            "print(child.pid, flush=True)"
        )
        with tempfile.TemporaryDirectory() as directory:
            started = time.monotonic()
            result = self._run(Path(directory), code, timeout=1.0)
            elapsed = time.monotonic() - started

        outcome, exit_status, stdout, stderr, detail = result
        self.assertIs(outcome, ExecutionOutcome.EXECUTION_FAILED)
        self.assertEqual(exit_status, 0)
        self.assertLess(elapsed, 3.0)
        self.assertIn("descendants remained", detail)
        self.assertIn("that group was terminated", detail)
        self.assertNotIn("cleanup could not be verified", detail)
        assert stdout is not None and stderr is not None
        self.assertIsNone(stdout.error)
        self.assertIsNone(stderr.error)
        self._assert_process_gone(int(stdout.stored.strip()))

    def test_reaped_group_requires_a_conclusive_result(self) -> None:
        # Exercise the query only. The lifecycle cases below use real processes.
        probe = execution_process._group_after_exit
        for final in (False, True):
            with (
                self.subTest(group_present=final),
                mock.patch.object(execution_process.sys, "platform", "darwin"),
                mock.patch.object(
                    execution_process,
                    "_process_group_exists",
                    side_effect=[PermissionError(errno.EPERM, "exiting")] * 6 + [final],
                ) as check,
                self.assertLogs(execution_process.__name__, level="DEBUG"),
            ):
                self.assertIs(probe(123, time.monotonic() + 2.0), final)
                self.assertEqual(check.call_count, 7)

    def test_reaped_group_does_not_ignore_probe_failures_or_extend_deadline(self) -> None:
        for system, code, remaining, calls in (
            ("darwin", errno.EPERM, 0.0, 1),
            ("darwin", errno.EACCES, 5.0, 1),
            ("darwin", errno.EIO, 5.0, 1),
            ("linux", errno.EPERM, 5.0, 1),
        ):
            with (
                self.subTest(system=system, code=code, remaining=remaining),
                mock.patch.object(execution_process.sys, "platform", system),
                mock.patch.object(
                    execution_process,
                    "_process_group_exists",
                    side_effect=OSError(code, os.strerror(code)),
                ) as check,
            ):
                with self.assertRaises(OSError) as raised:
                    execution_process._group_after_exit(123, time.monotonic() + remaining)
                self.assertEqual(raised.exception.errno, code)
                self.assertEqual(check.call_count, calls)

    def test_persistent_permission_error_stops_at_cleanup_limit(self) -> None:
        with (
            mock.patch.object(execution_process.sys, "platform", "darwin"),
            mock.patch.object(execution_process.time, "monotonic", side_effect=[1.0, 1.0, 2.1]),
            mock.patch.object(
                execution_process, "_process_group_exists", side_effect=PermissionError(errno.EPERM, "denied")
            ) as check,
        ):
            with self.assertRaises(PermissionError):
                execution_process._group_after_exit(123, 30.0)
            self.assertEqual(check.call_count, 1)

    def test_probe_waking_after_deadline_must_not_report_success(self) -> None:
        with (
            mock.patch.object(execution_process.sys, "platform", "darwin"),
            mock.patch.object(execution_process.time, "monotonic", side_effect=[1.0, 1.0, 2.0]),
            mock.patch.object(
                execution_process,
                "_process_group_exists",
                side_effect=[PermissionError(errno.EPERM, "exiting"), False],
            ) as check,
        ):
            with self.assertRaises(PermissionError):
                execution_process._group_after_exit(123, 1.5)
            self.assertEqual(check.call_count, 1)

    def test_cleanup_recheck_is_specific_to_darwin_eperm(self) -> None:
        for platform in ("darwin", "linux", "freebsd"):
            for code in (errno.EPERM, errno.EACCES, errno.EIO, errno.ESRCH):
                with self.subTest(platform=platform, code=code):
                    observed = execution_process._may_recheck_cleanup(
                        platform, OSError(code, os.strerror(code))
                    )
                    self.assertEqual(
                        observed, platform == "darwin" and code == errno.EPERM
                    )

    @unittest.skipUnless(os.name == "posix", "POSIX pipe selection is required")
    def test_large_streams_are_fully_hashed_but_prefix_bounded(self) -> None:
        stdout_bytes = 2 * 1024 * 1024
        stderr_bytes = 1024 * 1024
        code = (
            "import sys; "
            f"sys.stdout.buffer.write(b'x'*{stdout_bytes}); "
            f"sys.stderr.buffer.write(b'y'*{stderr_bytes})"
        )
        with tempfile.TemporaryDirectory() as directory:
            result = self._run(Path(directory), code, limit=97)

        outcome, _, stdout, stderr, detail = result
        self.assertIs(outcome, ExecutionOutcome.SUCCEEDED, detail)
        assert stdout is not None and stderr is not None
        for capture, expected_byte, observed in (
            (stdout, b"x", stdout_bytes),
            (stderr, b"y", stderr_bytes),
        ):
            self.assertEqual(capture.stored, expected_byte * 97)
            self.assertEqual(capture.observed_count, observed)
            self.assertEqual(
                capture.observed_digest,
                hashlib.sha256(expected_byte * observed).hexdigest(),
            )

    @unittest.skipUnless(os.name == "posix", "POSIX process groups are required")
    def test_termination_error_is_explicit_after_process_is_contained(self) -> None:
        def terminate_then_report_error(process) -> None:
            execution_process.terminate_process(process)
            raise OSError("injected termination receipt failure")

        with tempfile.TemporaryDirectory() as directory:
            result = self._run(
                Path(directory),
                "import os,time; print(os.getpid(), flush=True); time.sleep(10)",
                timeout=0.2,
                terminate=terminate_then_report_error,
            )

        outcome, _, stdout, _, detail = result
        self.assertIs(outcome, ExecutionOutcome.EXECUTION_FAILED)
        self.assertIn("termination receipt failure", detail)
        assert stdout is not None
        self._assert_process_gone(int(stdout.stored.strip()))

    @unittest.skipUnless(os.name == "posix", "POSIX process groups are required")
    def test_partial_selector_setup_failure_closes_streams_and_reaps_leader(
        self,
    ) -> None:
        real_popen = execution_process.subprocess.Popen
        real_set_blocking = execution_process.os.set_blocking
        spawned = []
        setup_calls = 0

        def record_process(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            spawned.append(process)
            return process

        def fail_second_stream(descriptor: int, blocking: bool) -> None:
            nonlocal setup_calls
            setup_calls += 1
            if setup_calls == 2:
                raise OSError("injected stderr selector setup failure")
            real_set_blocking(descriptor, blocking)

        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(
                execution_process.subprocess,
                "Popen",
                side_effect=record_process,
            ),
            mock.patch.object(
                execution_process.os,
                "set_blocking",
                side_effect=fail_second_stream,
            ),
        ):
            result = self._run(
                Path(directory),
                "import time; time.sleep(10)",
            )

        self.assertEqual(len(spawned), 1)
        process = spawned[0]
        self.assertIs(result[0], ExecutionOutcome.EXECUTION_FAILED)
        self.assertIn("selector setup failure", result[4])
        self.assertTrue(process.stdout.closed)
        self.assertTrue(process.stderr.closed)
        self.assertIsNotNone(process.returncode)
        self._assert_process_gone(process.pid)

    @unittest.skipUnless(os.name == "posix", "POSIX process groups are required")
    def test_unexpected_capture_exception_cleans_up_before_reraising(self) -> None:
        real_popen = execution_process.subprocess.Popen
        spawned = []

        def record_process(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            spawned.append(process)
            return process

        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(
                execution_process.subprocess,
                "Popen",
                side_effect=record_process,
            ),
            mock.patch.object(
                execution_process,
                "_capture_lifecycle",
                side_effect=RuntimeError("injected unexpected capture failure"),
            ),
            self.assertRaisesRegex(RuntimeError, "unexpected capture"),
        ):
            self._run(Path(directory), "import time; time.sleep(10)")

        self.assertEqual(len(spawned), 1)
        process = spawned[0]
        self.assertTrue(process.stdout.closed)
        self.assertTrue(process.stderr.closed)
        self.assertIsNotNone(process.returncode)
        self._assert_process_gone(process.pid)

    @unittest.skipUnless(os.name == "posix", "POSIX process groups are required")
    def test_cleanup_preserves_both_execution_and_termination_failures(self) -> None:
        failure = RuntimeError("capture failed")

        def failed_termination(process: subprocess.Popen[bytes]) -> None:
            raise RuntimeError("termination callback failed")

        with subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            start_new_session=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process:
            assert process.stdout is not None and process.stderr is not None
            with self.assertRaisesRegex(
                RuntimeError, "termination callback failed"
            ) as raised:
                execution_process._cleanup_after_unexpected_error(
                    process,
                    (process.stdout, process.stderr),
                    failed_termination,
                    failure,
                )
            self.assertIs(raised.exception.__cause__, failure)
            self.assertTrue(process.stdout.closed)
            self.assertTrue(process.stderr.closed)
            self.assertIsNotNone(process.returncode)
            self._assert_process_gone(process.pid)

    def test_non_posix_runtime_refuses_to_start_without_containment(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = Path(sys.executable).resolve()
            with (
                mock.patch.object(execution_process.os, "name", "nt"),
                mock.patch.object(execution_process.subprocess, "Popen") as popen,
            ):
                result = execution_process.run_process(
                    root,
                    executable,
                    ("-c", "raise SystemExit('must not run')"),
                    dict(os.environ),
                    1.0,
                    1024,
                    execution_process.terminate_process,
                )

        outcome, exit_status, stdout, stderr, detail = result
        self.assertIs(outcome, ExecutionOutcome.EXECUTION_FAILED)
        self.assertIsNone(exit_status)
        self.assertIsNone(stdout)
        self.assertIsNone(stderr)
        self.assertIn("containment is unavailable", detail)
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
