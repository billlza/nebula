"""Deadline-bound output capture and cooperative POSIX group containment.

Containment covers the leader and normal descendants that inherit its isolated
process group. An allowlisted program that deliberately escapes with ``setsid``
or daemonization is outside this standard-library boundary and must remain
forbidden by the caller's trusted-tool/cooperative-descendant policy.
"""

from __future__ import annotations

import errno
import logging
import os
import selectors
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from .execution_models import ExecutionOutcome
from .execution_stream_capture import _StreamCollector

_LOG = logging.getLogger(__name__)
_READ_CHUNK_BYTES = 64 * 1024
_CAPTURE_POLL_SECONDS = 0.05
_TERMINATION_GRACE_SECONDS = 1.0


@dataclass(slots=True)
class CapturedStream:
    stored: bytes
    observed_count: int
    observed_digest: str
    error: BaseException | None = None


@dataclass(slots=True)
class _LifecycleCapture:
    stdout: CapturedStream
    stderr: CapturedStream
    timed_out: bool = False
    lingering_descendants: bool = False
    error_detail: str | None = None


def run_process(
    root: Path,
    executable: Path,
    arguments: tuple[str, ...],
    environment: dict[str, str],
    timeout_seconds: float,
    artifact_limit: int,
    terminate_process: Callable[[subprocess.Popen[bytes]], None],
) -> tuple[
    ExecutionOutcome,
    int | None,
    CapturedStream | None,
    CapturedStream | None,
    str,
]:
    """Run one argv with one deadline covering process lifetime and pipe drain."""

    if os.name != "posix":
        return (
            ExecutionOutcome.EXECUTION_FAILED,
            None,
            None,
            None,
            (
                "required process-tree containment is unavailable on this platform; "
                "the command was not started"
            ),
        )

    deadline = time.monotonic() + timeout_seconds
    try:
        process = subprocess.Popen(
            (str(executable), *arguments),
            cwd=root,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            close_fds=True,
            start_new_session=True,
        )
    except FileNotFoundError:
        return (
            ExecutionOutcome.EXECUTABLE_UNAVAILABLE,
            None,
            None,
            None,
            "configured executable became unavailable before process creation",
        )
    except OSError as error:
        return (
            ExecutionOutcome.EXECUTION_FAILED,
            None,
            None,
            None,
            f"process creation failed: {error}",
        )

    assert process.stdout is not None and process.stderr is not None
    try:
        capture = _capture_lifecycle(
            process,
            process.stdout,
            process.stderr,
            artifact_limit,
            deadline,
            terminate_process,
        )
    except BaseException as execution_error:
        _cleanup_after_unexpected_error(
            process,
            (process.stdout, process.stderr),
            terminate_process,
            execution_error,
        )
        raise
    failure = capture.error_detail
    if capture.lingering_descendants:
        reason = "local process exited while descendants remained in its isolated process group"
        if failure is None:
            failure = reason + "; that group was terminated"
        else:
            failure = f"{reason}. {failure}"
    if failure is not None:
        return (
            ExecutionOutcome.EXECUTION_FAILED,
            process.returncode,
            capture.stdout,
            capture.stderr,
            failure,
        )
    if capture.timed_out:
        return (
            ExecutionOutcome.TIMED_OUT,
            process.returncode,
            capture.stdout,
            capture.stderr,
            f"local command exceeded its {timeout_seconds:g} second timeout",
        )
    if process.returncode == 0:
        return (
            ExecutionOutcome.SUCCEEDED,
            0,
            capture.stdout,
            capture.stderr,
            "allowlisted local command completed successfully",
        )
    return (
        ExecutionOutcome.NONZERO_EXIT,
        process.returncode,
        capture.stdout,
        capture.stderr,
        f"allowlisted local command exited with status {process.returncode}",
    )


def terminate_process(process: subprocess.Popen[bytes]) -> None:
    """Kill an inherited POSIX process group and synchronously reap its leader."""

    if os.name != "posix":
        raise RuntimeError(
            "reliable process-tree containment is unavailable on this platform"
        )
    _terminate_posix_process_group(process)


def _terminate_posix_process_group(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        if process.poll() is None:
            raise RuntimeError(
                "isolated process group disappeared while its leader was running"
            )
    if process.poll() is None:
        process.wait(timeout=_TERMINATION_GRACE_SECONDS)


def _cleanup_after_unexpected_error(
    process: subprocess.Popen[bytes],
    streams: tuple[BinaryIO, BinaryIO],
    terminate: Callable[[subprocess.Popen[bytes]], None],
    execution_error: BaseException,
) -> None:
    try:
        with ExitStack() as cleanup:
            for stream in streams:
                cleanup.callback(stream.close)
            try:
                terminate(process)
            except BaseException:
                # Reap the real child even if a custom termination hook failed.
                # A successful reap must still report the hook failure.
                _terminate_posix_process_group(process)
                raise
    except BaseException as error:
        error.add_note(
            "An unexpected process lifecycle failure was followed by a cleanup failure."
        )
        raise error from execution_error


def _capture_lifecycle(
    process: subprocess.Popen[bytes],
    stdout: BinaryIO,
    stderr: BinaryIO,
    artifact_limit: int,
    deadline: float,
    terminate: Callable[[subprocess.Popen[bytes]], None],
) -> _LifecycleCapture:
    selector = selectors.DefaultSelector()
    collectors = (
        _StreamCollector(stdout, artifact_limit),
        _StreamCollector(stderr, artifact_limit),
    )
    timed_out = False
    lingering_descendants = False
    errors: list[str] = []
    try:
        _register_collectors(selector, collectors, errors)
        while not errors:
            returncode = process.poll()
            if returncode is not None:
                try:
                    lingering_descendants = _group_after_exit(process.pid, deadline)
                except OSError as error:
                    errors.append(f"process-group state could not be verified: {error}")
                    break
                if lingering_descendants:
                    break
                if not selector.get_map():
                    break

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            wait_seconds = min(remaining, _CAPTURE_POLL_SECONDS)
            if selector.get_map():
                capture_error = _drain_ready(selector, wait_seconds)
                if capture_error is not None:
                    errors.append(capture_error)
            else:
                try:
                    process.wait(timeout=wait_seconds)
                except subprocess.TimeoutExpired:
                    pass

        if timed_out or lingering_descendants or errors:
            try:
                terminate(process)
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                errors.append(f"process-group termination failed: {error}")
            _finish_termination(process, selector, collectors, errors)
    finally:
        if selector.get_map():
            _close_remaining(
                selector,
                RuntimeError("output pipe remained open after lifecycle completion"),
            )
        selector.close()

    stream_error = next(
        (collector.error for collector in collectors if collector.error is not None),
        None,
    )
    if stream_error is not None and not errors:
        errors.append(f"output capture failed: {stream_error}")
    return _LifecycleCapture(
        stdout=CapturedStream(*collectors[0].snapshot()),
        stderr=CapturedStream(*collectors[1].snapshot()),
        timed_out=timed_out,
        lingering_descendants=lingering_descendants,
        error_detail="; ".join(errors) if errors else None,
    )


def _register_collectors(
    selector: selectors.BaseSelector,
    collectors: tuple[_StreamCollector, _StreamCollector],
    errors: list[str],
) -> None:
    for collector in collectors:
        try:
            descriptor = collector.stream.fileno()
            os.set_blocking(descriptor, False)
            selector.register(descriptor, selectors.EVENT_READ, data=collector)
        except (OSError, ValueError) as error:
            collector.error = error
            errors.append(f"output capture setup failed: {error}")
            return


def _drain_ready(
    selector: selectors.BaseSelector, timeout_seconds: float
) -> str | None:
    try:
        events = selector.select(timeout_seconds)
    except OSError as error:
        return f"output readiness polling failed: {error}"
    for key, _ in events:
        collector = key.data
        assert isinstance(collector, _StreamCollector)
        try:
            chunk = os.read(key.fd, _READ_CHUNK_BYTES)
        except BlockingIOError:
            continue
        except OSError as error:
            collector.error = error
            _close_collector(selector, key.fd, collector)
            return f"output capture failed: {error}"
        if chunk:
            collector.observe(chunk)
        else:
            _close_collector(selector, key.fd, collector)
    return None


def _may_recheck_cleanup(platform: str, error: OSError) -> bool:
    # A disappearing Darwin group can have no signalable members. EPERM
    # alone never proves absence. The final probe must be conclusive.
    return platform == "darwin" and error.errno == errno.EPERM


def _group_after_exit(group_id: int, deadline: float) -> bool:
    """Check a reaped leader's group within the original capture deadline."""

    # A disappearing group can outlast a polling interval. Use at most
    # the existing cleanup grace and never extend the command deadline.
    stop = min(deadline, time.monotonic() + _TERMINATION_GRACE_SECONDS)
    delay = 0.001
    while True:
        try:
            return _process_group_exists(group_id)
        except OSError as error:
            if not _may_recheck_cleanup(sys.platform, error):
                raise
            remaining = stop - time.monotonic()
            if remaining <= 0:
                raise
            _LOG.debug("Rechecking group %d after leader exit: %s", group_id, error)
            time.sleep(min(delay, remaining))
            if time.monotonic() >= stop:
                raise
            delay = min(2 * delay, _CAPTURE_POLL_SECONDS)


def _finish_termination(
    process: subprocess.Popen[bytes],
    selector: selectors.BaseSelector,
    collectors: tuple[_StreamCollector, _StreamCollector],
    errors: list[str],
) -> None:
    cleanup_deadline = time.monotonic() + _TERMINATION_GRACE_SECONDS
    while (remaining := cleanup_deadline - time.monotonic()) > 0:
        wait = min(remaining, _CAPTURE_POLL_SECONDS)
        if selector.get_map():
            capture_error = _drain_ready(selector, wait)
            if capture_error is not None:
                errors.append(capture_error)
        else:
            time.sleep(wait)
        process.poll()
        try:
            group_remaining = _process_group_exists(process.pid)
        except OSError as error:
            if _may_recheck_cleanup(sys.platform, error):
                _LOG.debug(
                    "Rechecking process group %d after termination: %s",
                    process.pid,
                    error,
                )
                continue
            errors.append(f"process-group cleanup could not be verified: {error}")
            break
        if (
            process.returncode is not None
            and not selector.get_map()
            and not group_remaining
        ):
            break

    if process.poll() is None:
        errors.append("process-group termination did not reap the local process")
    try:
        group_remaining = _process_group_exists(process.pid)
    except OSError as error:
        errors.append(f"process-group cleanup could not be verified: {error}")
    else:
        if group_remaining:
            errors.append("process group remained after termination")
    if selector.get_map():
        error = RuntimeError(
            "output pipes remained open after process-group termination"
        )
        errors.append(str(error))
        _close_remaining(selector, error)
    for collector in collectors:
        if not collector.stream.closed:
            _close_stream(collector, None)


def _close_remaining(selector: selectors.BaseSelector, error: BaseException) -> None:
    for key in tuple(selector.get_map().values()):
        collector = key.data
        assert isinstance(collector, _StreamCollector)
        if collector.error is None:
            collector.error = error
        _close_collector(selector, key.fd, collector)


def _close_collector(
    selector: selectors.BaseSelector,
    descriptor: int,
    collector: _StreamCollector,
) -> None:
    try:
        selector.unregister(descriptor)
    except KeyError:
        pass
    _close_stream(collector, collector.error)


def _close_stream(
    collector: _StreamCollector, prior_error: BaseException | None
) -> None:
    try:
        collector.stream.close()
    except OSError as error:
        collector.error = prior_error or error


def _process_group_exists(process_group_id: int) -> bool:
    try:
        os.killpg(process_group_id, 0)
    except ProcessLookupError:
        return False
    return True


__all__ = ["CapturedStream", "run_process", "terminate_process"]
