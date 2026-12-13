"""Replay the kernel's partial exit snapshot, using real /proc for confirmation."""
from __future__ import annotations

import os
import subprocess
import sys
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


def verify() -> None:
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
