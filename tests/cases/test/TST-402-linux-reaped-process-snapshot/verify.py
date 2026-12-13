"""Replay the kernel's partial exit snapshot, using real /proc for confirmation."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(os.environ["NEBULA_TESTS_ROOT"]) / "lib"))
import process_containment as runner


def exit_snapshot(pid: int) -> str:
    # do_task_stat() can lose the task's sighand after sampling its state.
    return f"{pid} (worker) X 0 -1 -1 0 -1 4227148 27 0 0 0 0 0 0 0 20 0 0 0 1928616 0 0"


def read_after_exit(pid: int) -> runner._PosixProcessRecord | None:
    # Only the boundary sample is replayed. The next read must go to the kernel.
    path = Path("/proc") / str(pid) / "stat"
    original = Path.read_text
    reads = 0

    def read(target: Path, **kwargs: str) -> str:
        nonlocal reads
        if target == path:
            reads += 1
            if reads == 1:
                return exit_snapshot(pid)
        return original(target, **kwargs)

    with patch.object(Path, "read_text", read):
        record = runner._linux_read_process_record(pid)
    if reads != 2:
        raise AssertionError(f"expected one fresh stat after exit snapshot, got {reads} reads")
    return record


def verify_exit_during_audit(*, delayed: bool) -> None:
    # Use only this child, with an explicit synthetic environment. A real
    # kernel snapshot precedes every transition, including the retained exit.
    token = "fixture-lifetime"
    code = "import os; os.write(1,b'R'); os.read(0,1)"
    with subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", code],
        env={runner.POSIX_CONTAINMENT_TOKEN_ENV: token},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as child:
        if child.stdin is None or child.stdout is None or child.stdout.read(1) != b"R":
            raise AssertionError("child startup handshake failed")
        observed = runner._linux_read_process_record(child.pid)
        if observed is None or not observed.is_live:
            raise AssertionError("fixture child was not live")

        def check_live() -> bool:
            return runner._linux_process_has_containment_token(
                observed, token, deadline=time.monotonic() + 1
            )

        if not check_live():
            raise AssertionError("lost the live child")

        # Deny just the controlled child's supplemental read. A stable live
        # process must fail closed and retain the original operating system error.
        original = Path.open
        target = Path("/proc") / str(child.pid) / "environ"

        denied_reads = 0

        def denied(path: Path, *args, **kwargs):
            nonlocal denied_reads
            if path == target:
                denied_reads += 1
                raise PermissionError("fixture read denied")
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", denied):
            try:
                check_live()
            except runner.InvocationError as exc:
                if not isinstance(exc.__cause__, PermissionError):
                    raise
            else:
                raise AssertionError("denied access to a live process was treated as exit")
            with patch.object(time, "sleep", side_effect=AssertionError("wait past deadline")):
                try:
                    runner._linux_process_has_containment_token(
                        observed, token, deadline=time.monotonic() - 1
                    )
                except runner.InvocationError as exc:
                    if not isinstance(exc.__cause__, PermissionError):
                        raise
                else:
                    raise AssertionError("expired confirmation budget accepted a live denial")
        print("live-denial-retained")

        # The immediate case exits before the read. In the delayed case,
        # first deny the read while it is still alive, then release the child
        # just after the kernel returns a live confirmation. Only a further
        # real snapshot can establish its exit. Neither case reaps it here.
        denied_reads = 0
        read_record = runner._linux_read_process_record
        gate = child.stdin

        def release_after_snapshot(pid: int) -> runner._PosixProcessRecord | None:
            current = read_record(pid)
            if pid == child.pid and not gate.closed and (not delayed or denied_reads):
                gate.close()
                os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)
            return current

        with (
            patch.object(runner, "_linux_read_process_record", release_after_snapshot),
            patch.object(Path, "open", denied) if delayed else nullcontext(),
        ):
            if check_live():
                raise AssertionError("an exited process was reported as live")
        if delayed and denied_reads != 1:
            raise AssertionError(f"expected exactly one denied read, got {denied_reads}")
        zombie = read_record(child.pid)
        if zombie is None or zombie.identity != observed.identity or zombie.state != "Z":
            raise AssertionError("exit audit lost or reaped the retained child")
        if check_live():
            raise AssertionError("a stale live snapshot matched a retained zombie")
        if child.wait(timeout=5) != 0:
            raise AssertionError("child failed")
        print("delayed-exit-confirmed" if delayed else "retained-exit-confirmed")


def verify() -> None:
    verify_exit_during_audit(delayed=False)
    verify_exit_during_audit(delayed=True)
    with subprocess.Popen([sys.executable, "-I", "-c", "pass"], start_new_session=True) as child:
        os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        zombie = runner._linux_read_process_record(child.pid)
        if zombie is None or zombie.state != "Z" or zombie.session_id != child.pid:
            raise AssertionError(f"lost retained zombie anchor: {zombie}")
        if child.wait(timeout=5) != 0:
            raise AssertionError("fixture child failed")
    gone = read_after_exit(child.pid)
    if gone is not None and gone.identity == zombie.identity:
        raise AssertionError(f"reaped worker retained: {gone}")
    print("reaped-worker-confirmed")

    pid = os.getpid()
    current = runner._linux_read_process_record(pid)
    observed = read_after_exit(pid)
    if current is None or observed is None or observed.identity != current.identity:
        raise AssertionError(f"lost current identity: {observed}")
    if observed.process_group_id != os.getpgrp() or observed.session_id != os.getsid(pid):
        raise AssertionError("live process did not retain its group and session")
    print("live-identity-confirmed")

    with patch.object(Path, "read_text", return_value=exit_snapshot(pid)) as reads:
        invalid = runner._linux_read_process_record(pid)
    if invalid is None or reads.call_count != 2:
        raise AssertionError("persistent invalid group was treated as a vanished process")
    domain = runner._PosixDescendantDomain(invalid.identity, {invalid.identity}, set())
    try:
        runner._extend_posix_descendant_domain(domain, {pid: invalid}, require_live_leader=False)
    except runner.InvocationError as exc:
        if "unsafe process group or session" not in str(exc):
            raise
    else:
        raise AssertionError("persistent invalid group was accepted")
    print("invalid-group-rejected")

    with patch.object(Path, "read_text", side_effect=[exit_snapshot(pid), PermissionError()]):
        try:
            runner._linux_read_process_record(pid)
        except runner.InvocationError as exc:
            if "permission denied" not in str(exc):
                raise
        else:
            raise AssertionError("failed confirmation must not hide a permission error")
    print("permission-error-retained")


if __name__ == "__main__":
    verify()
