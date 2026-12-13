"""Exercise the bounded service log using real child processes and file descriptors."""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import BinaryIO

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
try:
    from service_probe import (
        ServiceProbeCleanupError,
        ServiceProbeWaitError,
        await_listener_bound,
        start_process,
    )
finally:
    sys.path.pop(0)


class ServiceLogTests(unittest.TestCase):
    def test_listener_is_flushed_and_later_metrics_reach_the_same_log(self) -> None:
        event = b'{"event":"listener_bound","port":43210}' + b"\n"
        metric = b'{"signal":"metric","value":2}' + b"\n"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            log = root / "observe.ndjson"
            resume = root / "resume"
            source = (
                "import os, sys, time\n"
                f"os.write(2, {event!r})\n"
                "while not os.path.exists(sys.argv[1]): time.sleep(0.02)\n"
                f"os.write(2, {metric!r})\n"
                "time.sleep(30)\n"
            )
            with log.open("xb") as stream:
                proc, output = start_process(
                    [sys.executable, "-c", source, str(resume)],
                    "listener_bound",
                    stderr_log=stream,
                    max_captured_bytes=len(event) + len(metric),
                )
                try:
                    _, port = await_listener_bound(
                        proc, output, timeout=10, timeout_mode="exact"
                    )
                    self.assertEqual(port, 43210)
                    self.assertEqual(log.read_bytes(), event)
                    resume.touch()
                    deadline = time.monotonic() + 5
                    while (
                        log.stat().st_size == len(event) and time.monotonic() < deadline
                    ):
                        time.sleep(0.02)
                finally:
                    _, stderr = output.finish()
                self.assertFalse(stream.closed)
                self.assertTrue(proc.containment_sealed)
                self.assertEqual(log.read_bytes(), event + metric)
                self.assertEqual(stderr.encode(), event + metric)

    def _check_rejected_log(
        self, stream: BinaryIO, limit: int, waiting_error: str, cleanup_error: str
    ) -> None:
        event = b'{"event":"listener_bound","port":1}\n'
        source = f"import os, time; os.write(2, {event!r}); time.sleep(30)"
        proc, output = start_process(
            [sys.executable, "-c", source],
            "listener_bound",
            stderr_log=stream,
            max_captured_bytes=limit,
        )
        try:
            with self.assertRaisesRegex(ServiceProbeWaitError, waiting_error):
                await_listener_bound(proc, output, timeout=10, timeout_mode="exact")
        finally:
            with self.assertRaisesRegex(ServiceProbeCleanupError, cleanup_error):
                output.finish()
        self.assertTrue(proc.containment_sealed)

    def test_log_limit_failure_precedes_readiness_and_survives_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "limited.ndjson"
            reason = "service log exceeded 16 bytes"
            with log.open("xb") as stream:
                self._check_rejected_log(stream, 16, reason, reason)
            self.assertLessEqual(log.stat().st_size, 16)

    def test_unwritable_log_never_signals_a_successful_bind(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "readonly.ndjson"
            log.write_bytes(b"preserved")
            with log.open("rb") as stream:
                self._check_rejected_log(
                    stream, 256, "stderr output drain failed", "failed while draining"
                )
            self.assertEqual(log.read_bytes(), b"preserved")
