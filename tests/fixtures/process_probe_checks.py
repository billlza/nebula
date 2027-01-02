"""Process lifetime assertions shared by the real runner and service probes."""

from __future__ import annotations

import json
import os
import signal
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel.OpenProcess.restype = wintypes.HANDLE
    _kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel.WaitForSingleObject.restype = wintypes.DWORD
    _kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel.CloseHandle.restype = wintypes.BOOL
    _SYNCHRONIZE = 0x00100000
    _ERROR_INVALID_PARAMETER = 87
    _WAIT_OBJECT_0 = 0
    _WAIT_TIMEOUT = 258


_PROBE_INPUT = Path("fixtures") / "nested" / "input.txt"
_PROBE_CONTENT = b"runner input\n"


def infrastructure_root() -> Path:
    """Give each nested runner a real fixture, independent of the compiler corpus."""
    # The outer case owns work/ and removes it after the probe. The nested
    # runner must still copy the input, create its shim and clean its sandbox.
    root = Path(tempfile.mkdtemp(prefix="runner-", dir="work")).resolve()
    source = root / _PROBE_INPUT
    source.parent.mkdir(parents=True)
    source.write_bytes(_PROBE_CONTENT)
    return root


def verify_infrastructure_copy(root: Path, sandbox: Path) -> None:
    source = root / _PROBE_INPUT
    copied = sandbox / _PROBE_INPUT
    if copied.is_symlink() or copied.samefile(source) or copied.read_bytes() != _PROBE_CONTENT:
        raise RuntimeError("nested runner did not copy its input into an independent file")


def publish_state(path: Path, value: str) -> None:
    """Make a complete record visible before another process can read it."""

    remaining = memoryview(value.encode("utf-8"))
    # A reader may start as soon as the final name appears. Close the staging
    # file before replacing the destination, including on Windows.
    pending = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=f".{path.name}.", mode="wb", buffering=0, delete=False
        ) as output:
            pending = Path(output.name)
            while remaining:
                written = output.write(remaining)
                if written is None or written <= 0:
                    raise OSError(f"incomplete probe record: {path}")
                remaining = remaining[written:]
        pending.replace(path)
    except BaseException as error:
        if pending is not None:
            try:
                pending.unlink(missing_ok=True)
            except OSError as cleanup_error:
                error.add_note(f"could not remove {pending}: {cleanup_error}")
        raise


def assert_stable_heartbeat(heartbeat: Path, interval: float) -> None:
    """An empty or malformed file does not prove that the writer stopped."""

    first = heartbeat.read_text(encoding="utf-8")
    if not first.isascii() or not first.isdecimal():
        raise RuntimeError(f"{heartbeat} is not a complete heartbeat counter")
    time.sleep(interval)
    second = heartbeat.read_text(encoding="utf-8")
    if first != second:
        raise RuntimeError(
            f"{heartbeat} changed after cleanup: {first!r} -> {second!r}"
        )


def process_alive(pid: int) -> bool:
    if type(pid) is not int or pid <= 1:
        raise ValueError(f"invalid probe PID: {pid!r}")
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    # os.kill(pid, 0) is not a Windows liveness query. Even an exited leader
    # can retain a PID while a Popen handle is open. Only wait on the object.
    handle = _kernel.OpenProcess(_SYNCHRONIZE, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == _ERROR_INVALID_PARAMETER:
            return False
        raise ctypes.WinError(error)
    try:
        status = _kernel.WaitForSingleObject(handle, 0)
        if status == _WAIT_OBJECT_0:
            return False
        if status == _WAIT_TIMEOUT:
            return True
        raise ctypes.WinError(ctypes.get_last_error())
    finally:
        if not _kernel.CloseHandle(handle):
            raise ctypes.WinError(ctypes.get_last_error())


def assert_stopped(*pids: int) -> None:
    deadline = time.monotonic() + 5.0
    while active := [pid for pid in pids if process_alive(pid)]:
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"contained process tree retained live processes: {active}"
            )
        time.sleep(0.05)


def assert_detached_child(domain_path: Path, heartbeat: Path, interval: float) -> None:
    if not domain_path.is_file() or not heartbeat.is_file():
        raise RuntimeError(
            f"detached child did not publish its proof files: {domain_path}"
        )
    domain = json.loads(domain_path.read_text(encoding="utf-8"))
    child_pid = domain.get("child_pid")
    if type(child_pid) is not int or child_pid <= 1:
        raise RuntimeError(f"child identity drifted: {domain!r}")
    if os.name == "nt":
        parent_pid = domain.get("parent_pid")
        if type(parent_pid) is not int or parent_pid <= 1 or parent_pid == child_pid:
            raise RuntimeError(f"Windows process tree identity drifted: {domain!r}")
        assert_stopped(parent_pid, child_pid)
    else:
        parent_sid = domain.get("parent_sid")
        if (
            domain.get("child_pgid") != child_pid
            or domain.get("child_sid") != child_pid
            or type(parent_sid) is not int
            or parent_sid <= 1
            or parent_sid == child_pid
        ):
            raise RuntimeError(f"detached-session proof drifted: {domain!r}")
    assert_stable_heartbeat(heartbeat, interval)


def verify_windows_job_retry(owner) -> None:
    from process_containment import InvocationError

    job = owner._job
    if job is None or job.closed or owner.wait(timeout=5.0) != 0:
        raise RuntimeError("expected ownership of an exited Windows leader")
    wait_until_empty = job.wait_until_empty
    attempts = 0

    def fail_first_wait(timeout: float) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise InvocationError("injected Job drain failure")
        wait_until_empty(timeout)

    # On Windows finish() retries convergence inside failure cleanup. Verify
    # both that the injected failure is surfaced and the real Job is drained.
    job.wait_until_empty = fail_first_wait
    try:
        try:
            owner.finish()
        except InvocationError as exc:
            if "injected Job drain failure" not in str(
                exc
            ) or "cleanup failures" in str(exc):
                raise RuntimeError(f"unexpected Windows cleanup result: {exc}") from exc
        else:
            raise RuntimeError("injected Job drain failure was accepted")
    finally:
        job.wait_until_empty = wait_until_empty
    if (
        attempts != 2
        or not owner.containment_sealed
        or not job.closed
        or owner.returncode != 0
        or not owner.stdout_collector.is_finished()
        or not owner.stderr_collector.is_finished()
    ):
        raise RuntimeError(
            f"Windows Job cleanup did not converge in two attempts: {attempts}"
        )


def wait_for_spawn_gate(path: Path, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() >= deadline:
            raise RuntimeError("late-spawn gate was not released")
        time.sleep(0.01)


def verify_windows_late_spawn(fixture: Path, prefix: str, timeout: float) -> None:
    from process_containment import ProcessContainmentPolicy, start_long_lived_process

    # Windows cancels the entire Job, without a POSIX SIGTERM handler. Hold
    # the launcher until the owner observes it, then spawn just before cancel.
    gate = Path("work") / f"{prefix}-spawn.txt"
    ready = Path("work") / f"{prefix}-ready.txt"
    for path in (gate, ready):
        path.unlink(missing_ok=True)
    owner = start_long_lived_process(
        [sys.executable, str(fixture), "windows-late-spawn-target", prefix],
        cwd=Path.cwd(),
        env=dict(os.environ),
        containment_policy=ProcessContainmentPolicy.OS_ENFORCED_RECURSIVE,
        thread_name_prefix="windows-late-spawn",
    )
    try:
        if owner._job.active_processes() != 1:
            raise RuntimeError("Windows Job did not start with a single leader")
        gate.touch(exist_ok=False)
        deadline = time.monotonic() + timeout
        while not ready.exists() and time.monotonic() < deadline:
            if owner.poll() is not None:
                raise RuntimeError(
                    f"late-spawn leader exited early: {owner.snapshots()!r}"
                )
            time.sleep(0.01)
        if not ready.is_file() or owner._job.active_processes() != 2:
            raise RuntimeError("late child did not join its parent's Job")
    finally:
        try:
            owner.cancel()
        finally:
            owner.finish()
    if not owner.containment_sealed or not owner._job.closed:
        raise RuntimeError("late-spawn Job retained ownership after cancellation")


def verify_windows_service_owner(fixture: Path) -> None:
    import service_probe as probe

    signals = (signal.SIGINT, signal.SIGTERM)
    before = tuple(map(signal.getsignal, signals))

    def launch_and_finish() -> None:
        proc, output = probe.start_process(
            [sys.executable, str(fixture), "write-process-tree"],
            "listener_bound",
            thread_name_prefix="windows-worker-service",
        )
        try:
            payload = probe.wait_for_listener_bound(proc, output, timeout=5.0)[0]
            if proc._job.active_processes() != 2 or payload["parent_pid"] != proc.pid:
                raise RuntimeError(f"service process ownership drifted: {payload!r}")
            if probe._service_signal_handlers_installed or probe._active_service_owners:
                raise RuntimeError("Windows worker acquired POSIX signal ownership")
            proc.cancel()
        finally:
            probe.terminate_process(proc, output)
        assert_stopped(proc.pid, payload["descendant_pid"])
        if (
            not proc.containment_sealed
            or not proc._job.closed
            or not output._signal_registration_released
            or not output.stdout.is_finished()
            or not output.stderr.is_finished()
        ):
            raise RuntimeError("worker did not release its service resources")

    with ThreadPoolExecutor(max_workers=1) as worker:
        worker.submit(launch_and_finish).result(timeout=10.0)
    if tuple(map(signal.getsignal, signals)) != before:
        raise RuntimeError("Windows service changed application signal handlers")
