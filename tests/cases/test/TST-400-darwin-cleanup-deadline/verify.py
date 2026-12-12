from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path
from types import FrameType

sys.path.insert(0, str(Path(os.environ["NEBULA_TESTS_ROOT"]) / "lib"))
import process_containment as runner

CHILD = """
import os, signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
print(os.getpid(), flush=True)
time.sleep(60)
"""


def verify(*, delay_force: bool) -> None:
    delayed: list[str] = []

    def delay_audit(frame: FrameType, event: str, _arg: object) -> None:
        # Pause at the real audit boundary. No synthetic clock, process table
        # or pipe records: the runner must still terminate and reap the child.
        if event != "call" or frame.f_code is not runner._darwin_process_has_pipe_anchor.__code__:
            return
        caller = frame.f_back
        while caller:
            if caller.f_code is runner._converge_posix_descendant_signal.__code__:
                if caller.f_locals["sig"] != signal.SIGTERM:
                    return
                stage = "grace"
                break
            if caller.f_code is runner._kill_posix_descendant_domain.__code__:
                if not delay_force:
                    return
                stage = "force"
                break
            caller = caller.f_back
        else:
            return
        if stage in delayed:
            return
        delayed.append(stage)
        time.sleep(max(0, frame.f_locals["deadline"] - time.monotonic()) + 0.02)

    previous = sys.getprofile()
    sys.setprofile(delay_audit)
    try:
        result = runner.run_contained_command(
            [sys.executable, "-c", CHILD],
            cwd=Path.cwd(),
            shell=False,
            env=dict(os.environ),
            timeout_sec=1.0,
            containment_policy=runner.ProcessContainmentPolicy.TRUSTED_COOPERATIVE,
        )
    except runner.InvocationError as exc:
        if not delay_force or not exc.timed_out or "pipe scan exceeded its deadline" not in str(exc):
            raise
        output = exc.output
    else:
        if delay_force or result.returncode != 124 or not result.timed_out or not result.containment_complete:
            raise AssertionError(f"unexpected termination outcome: {result!r}")
        output = result.stdout
    finally:
        sys.setprofile(previous)
    if delayed != (["grace", "force"] if delay_force else ["grace"]):
        raise AssertionError(f"did not exercise the intended deadline boundaries: {delayed}")
    pid = int(output.splitlines()[0])
    if pid <= 0:
        raise AssertionError("expected a positive test process identifier")
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return
    raise AssertionError("the runner left its test child alive")


verify(delay_force=False)
print("fresh-audit-reaped-child")
verify(delay_force=True)
print("force-deadline-remained-an-error")
