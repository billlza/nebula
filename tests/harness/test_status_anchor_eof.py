"""Require actual EOF before a post-exit pipe observation can succeed."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from tests.lib import process_containment as runner


@unittest.skipUnless(os.name == "posix", "Only POSIX containment uses pipe anchors")
class AnchorCompletionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, self.read_fd)
        self.writer = self.enterContext(os.fdopen(write_fd, "wb", buffering=0))
        os.set_blocking(self.read_fd, False)
        self.assertTrue(runner._posix_anchor_has_writers(self.read_fd))

    def test_last_writer_must_close_before_confirmation(self) -> None:
        with ThreadPoolExecutor(max_workers=1) as pool:
            close = pool.submit(self.writer.close)
            self.assertTrue(
                runner._wait_for_anchor_eof(self.read_fd, time.monotonic() + 5)
            )
            close.result(timeout=5)
        self.assertFalse(runner._posix_anchor_has_writers(self.read_fd))

    def test_delayed_close_uses_remaining_budget(self) -> None:
        # A final writer can disappear after a periodic scan interval.
        # The existing cleanup deadline is the bound for this single wait.
        def delayed_close() -> None:
            time.sleep(0.3)
            self.writer.close()

        with ThreadPoolExecutor(max_workers=1) as pool:
            close = pool.submit(delayed_close)
            confirmed = runner._wait_for_anchor_eof(self.read_fd, time.monotonic() + 2)
            close.result(timeout=2)
        self.assertTrue(confirmed)
        self.assertFalse(runner._posix_anchor_has_writers(self.read_fd))

    def test_persistent_writer_does_not_confirm(self) -> None:
        self.assertFalse(
            runner._wait_for_anchor_eof(self.read_fd, time.monotonic() + 0.01)
        )
        self.assertTrue(runner._posix_anchor_has_writers(self.read_fd))

    def test_expired_budget_cannot_be_restarted(self) -> None:
        expired = time.monotonic()
        self.writer.close()
        self.assertFalse(runner._wait_for_anchor_eof(self.read_fd, expired))

    def test_readable_data_is_not_eof(self) -> None:
        self.writer.write(b"x")
        self.writer.close()
        with self.assertRaisesRegex(runner.InvocationError, "unexpected data"):
            runner._wait_for_anchor_eof(self.read_fd, time.monotonic() + 5)

    def test_leader_exit_alone_cannot_seal_the_domain(self) -> None:
        # Retain one real writer after the owned leader exits. Neither an empty
        # process snapshot nor the end of the wait budget proves pipe closure.
        # Match the launcher's ordering. The leader must still exist during
        # the first snapshot. A separate stdin pipe releases it after capture.
        command = "import sys; sys.exit(0 if sys.stdin.buffer.read(1) == b'x' else 1)"
        with subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", command],
            stdin=subprocess.PIPE,
            start_new_session=True,
            pass_fds=(self.writer.fileno(),),
        ) as leader:
            domain, _ = runner._capture_posix_descendant_domain(
                leader, anchor=(self.read_fd, None, None)
            )
            assert leader.stdin is not None
            self.assertEqual(leader.stdin.write(b"x"), 1)
            leader.stdin.close()
            self.assertTrue(runner._wait_for_posix_leader_exit(leader, 5))
            with self.assertRaisesRegex(runner.InvocationError, "still has writers"):
                runner._audit_posix_descendant_domain(
                    domain, deadline=time.monotonic() + 5
                )
            self.writer.close()
            with self.assertRaises(runner._PosixAuditDeadline):
                runner._audit_posix_descendant_domain(domain, deadline=time.monotonic())
            self.assertEqual(
                runner._audit_posix_descendant_domain(
                    domain, deadline=time.monotonic() + 5
                ),
                (),
            )
            self.assertEqual(leader.wait(timeout=5), 0)

    def test_missing_pipe_is_an_error(self) -> None:
        with self.assertRaisesRegex(runner.InvocationError, "not owned"):
            runner._posix_anchor_has_writers(-1)
