"""Opt-in test for an isolated Linux VM with systemd --user and cgroup v2.

Use only the worker built by verify.py. The memory test refuses to run
outside its own capped unit. No system unit or persistent file is installed.
"""

import argparse
import contextlib
import http.client
import mmap
import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

CONTROL = ["systemctl", "--user"]
MAXIMUM = 64 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def wait_for(check, reason, seconds=12):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.05)
    raise TimeoutError(reason)


def run(*args):
    result = subprocess.run(
        args, check=False, text=True, capture_output=True, timeout=15
    )
    require(
        result.returncode == 0,
        f"{args[0]} failed ({result.returncode}): {result.stderr}",
    )
    return result.stdout.strip()


def status(name):
    out = run(
        *CONTROL,
        "show",
        name,
        "-p",
        "MainPID,NRestarts,ActiveState,Result,WatchdogTimestampMonotonic,ControlGroup,NFileDescriptorStore",
    )
    return dict(line.split("=", 1) for line in out.splitlines())


def group_path():
    line = Path("/proc/self/cgroup").read_text().strip()
    require(line.startswith("0::/"), "require unified cgroup v2")
    return Path("/sys/fs/cgroup") / line[4:]


def check_limits(group, name):
    require(
        group.name == name and name.startswith("nebula-recovery-"), "test unit mismatch"
    )
    for key, value in (
        ("memory.max", MAXIMUM),
        ("memory.high", 60 * 1024 * 1024),
        ("memory.swap.max", 0),
        ("memory.oom.group", 1),
        ("pids.max", 24),
    ):
        require((group / key).read_text().strip() == str(value), f"missing limit {key}")


def worker_entry(name, program, root):
    check_limits(group_path(), name)
    # Exec preserves the PID selected by systemd. The helper remains in the
    # service cgroup and can consume only that unit's test allowance.
    if (root / "arm-pressure").exists():
        pid = os.fork()
        if pid == 0:
            wait_for((root / "pressure").exists, "pressure gate timed out", 30)
            (root / "arm-pressure").unlink()
            check_limits(group_path(), name)
            # A page fault per write may spend the whole watchdog window
            # in memory.high reclaim without ever reaching memory.max.
            # Request one bounded, writable prefault inside the verified unit.
            flags = mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS | mmap.MAP_POPULATE
            with mmap.mmap(-1, MAXIMUM + 16 * 1024 * 1024, flags=flags):
                raise RuntimeError("prefault returned without a group OOM kill")
        (root / "helper").write_text(str(pid))
    os.execv(program, [str(program)])


class Unit:
    def __init__(self, base, program, pressure=False):
        self.name = f"nebula-recovery-{uuid.uuid4().hex}.service"
        self.program = program
        self.pressure = pressure
        self.root = base / self.name
        self.root.mkdir()
        if pressure:
            (self.root / "arm-pressure").touch()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]

    def start(self):
        properties = [
            "Type=notify",
            "NotifyAccess=main",
            "FileDescriptorStoreMax=1",
            "FileDescriptorStorePreserve=restart",
            "KillMode=control-group",
            "NoNewPrivileges=yes",
            "LimitCORE=0",
            # Separate the memory-kill experiment from a short watchdog.
            "WatchdogSec=90s" if self.pressure else "WatchdogSec=3s",
            "WatchdogSignal=SIGKILL",
            "TimeoutStartSec=6s",
            "TimeoutStopSec=3s",
            "Restart=on-failure",
            "RestartSec=300ms",
            "StartLimitIntervalSec=2min",
            "StartLimitBurst=4",
            "StartLimitAction=none",
            "MemoryHigh=60M",
            "MemoryMax=64M",
            "MemorySwapMax=0",
            "TasksMax=24",
            "OOMPolicy=kill",
        ]
        environment = [
            "NEBULA_SYSTEMD_WATCHDOG=1",
            "NEBULA_SYSTEMD_FDSTORE=1",
            "NEBULA_BIND_HOST=127.0.0.1",
            f"NEBULA_PORT={self.port}",
            "NEBULA_PANIC_TO_500=1",
            "NEBULA_DRAIN_POLL_MS=50",
            f"NEBULA_SHUTDOWN_FILE={self.root}/stop",
            "NEBULA_REQUEST_TIMEOUT_MS=250",
            "NEBULA_HANDLER_TIMEOUT_MS=200",
            "NEBULA_WRITE_TIMEOUT_MS=250",
            "NEBULA_KEEP_ALIVE=1",
            "NEBULA_KEEP_ALIVE_IDLE_TIMEOUT_MS=250",
        ]
        command = [
            "systemd-run",
            "--user",
            "--unit=" + self.name,
            "--working-directory=" + str(self.root),
        ]
        command.extend("--property=" + item for item in properties)
        command.extend("--setenv=" + item for item in environment)
        run(
            *command,
            sys.executable,
            "-I",
            str(Path(__file__).resolve()),
            "--child",
            self.name,
            str(self.root),
            str(self.program),
        )
        st = status(self.name)
        check_limits(Path("/sys/fs/cgroup") / st["ControlGroup"].lstrip("/"), self.name)
        require(st["ActiveState"] == "active", "no READY notification")
        require(
            st["NFileDescriptorStore"] == "1", f"manager did not retain listener: {st}"
        )
        self.health()
        return self

    def health(self):
        with contextlib.closing(
            http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        ) as client:
            client.request("GET", "/healthz", headers={"Connection": "close"})
            response = client.getresponse()
            require(
                response.status == 200 and b"test-worker" in response.read(),
                "unhealthy replacement",
            )

    def signal(self, sig):
        run(*CONTROL, "kill", "--kill-whom=main", "--signal=" + sig, self.name)

    def replaced(self, before, cause, witness):
        def active():
            witness.health()
            current = status(self.name)
            if (
                current["ActiveState"] == "active"
                and current["MainPID"] != before["MainPID"]
            ):
                return current
            return None

        try:
            current = wait_for(active, cause, 60 if self.pressure else 12)
        except TimeoutError as exc:
            if self.pressure:
                group = Path("/sys/fs/cgroup") / before["ControlGroup"].lstrip("/")
                events = group / "memory.events"
                if events.is_file():
                    exc.add_note(f"worker memory events: {events.read_text().strip()}")
            raise
        require(
            int(current["NRestarts"]) == int(before["NRestarts"]) + 1,
            "unbounded restart",
        )
        require(current["NFileDescriptorStore"] == "1", "listener store lost")
        print(cause, before["MainPID"], "->", current["MainPID"], flush=True)
        return current

    @contextlib.contextmanager
    def queued_connection(self):
        # Wait for the main process to stop before connecting. The worker
        # cannot have accepted this connection. Send only once, with no
        # client retry or reconnect, then read from the very same socket.
        pid = status(self.name)["MainPID"]
        self.signal("STOP")
        wait_for(
            lambda: "\nState:\tT" in Path(f"/proc/{pid}/status").read_text(),
            "worker never stopped",
        )
        with socket.create_connection(("127.0.0.1", self.port), timeout=2) as conn:
            yield conn

    @contextlib.contextmanager
    def queued_request(self):
        with self.queued_connection() as conn:
            conn.sendall(
                b"GET /healthz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
            )
            yield
            with http.client.HTTPResponse(conn) as response:
                response.begin()
                require(
                    response.status == 200 and b"test-worker" in response.read(),
                    "replacement did not serve the queued request",
                )
        print("same queued connection served after replacement", flush=True)

    def stop(self):
        if status(self.name)["ActiveState"] != "inactive":
            run(*CONTROL, "stop", self.name)
        if status(self.name)["ActiveState"] == "failed":
            run(*CONTROL, "reset-failed", self.name)


def exercise(program, base, *, unit_type=Unit):
    require(os.getuid() != 0, "run under a dedicated unprivileged test account")
    with contextlib.ExitStack() as cleanup:

        def start(pressure=False):
            unit = unit_type(base, program, pressure)
            cleanup.callback(unit.stop)
            return unit.start()

        witness = start()
        first = status(witness.name)
        victim = start()
        initial = status(victim.name)
        time.sleep(3.4)
        ready = status(victim.name)
        require(
            ready["MainPID"] == initial["MainPID"]
            and int(ready["WatchdogTimestampMonotonic"])
            > int(initial["WatchdogTimestampMonotonic"]),
            "idle service did not report progress",
        )
        print("idle heartbeats confirmed", flush=True)
        with victim.queued_request():
            current = victim.replaced(ready, "stalled worker", witness)
        victim.health()
        with victim.queued_request():
            victim.signal("KILL")
            current = victim.replaced(current, "worker killed", witness)
        victim.health()
        victim.signal("KILL")
        current = victim.replaced(current, "last permitted restart", witness)
        victim.health()
        victim.signal("KILL")
        failed = wait_for(
            lambda: (
                s if (s := status(victim.name))["ActiveState"] == "failed" else None
            ),
            "start limit",
        )
        # systemd can retain the triggering signal as Result. Prove
        # refusal through the manager journal and the exact start count.
        history = run(
            "journalctl", "--user", "--no-pager", "--quiet", "-u", victim.name
        )
        require(
            "Start request repeated too quickly" in history
            and history.count("Started " + victim.name + " ") == 4
            and "result 'watchdog'" in history
            and int(failed["MainPID"]) == 0,
            f"missing watchdog or restart budget evidence: {failed}",
        )
        time.sleep(0.7)
        require(
            status(victim.name)["ActiveState"] == "failed", "restart storm continued"
        )
        require(
            status(victim.name)["NFileDescriptorStore"] == "0",
            "failed unit retained socket",
        )
        print("restart budget stopped crash loop and released listener", flush=True)
        witness.health()

        # Tighten only the transient fixture's hard limit to equal its
        # high threshold. The running worker must revoke its own health
        # report before the manager's watchdog would expire.
        drift = start()
        run(*CONTROL, "set-property", "--runtime", drift.name, "MemoryMax=60M")
        wait_for(
            lambda: (
                "watchdog owner or cgroup limits lost"
                in run(
                    "journalctl", "--user", "--no-pager", "--quiet", "-u", drift.name
                )
            ),
            "continued heartbeats without a memory safety margin",
        )
        drift.stop()
        witness.health()
        print("lost cgroup protection rejected on heartbeat", flush=True)

        limited = start(pressure=True)
        current = status(limited.name)
        helper = int((limited.root / "helper").read_text())
        group = Path("/sys/fs/cgroup") / current["ControlGroup"].lstrip("/")
        require(
            str(helper) in (group / "cgroup.procs").read_text().split(),
            "helper outside worker group",
        )
        with limited.queued_request():
            (limited.root / "pressure").touch()
            wait_for(
                lambda: not (limited.root / "arm-pressure").exists(),
                "helper did not run",
            )
            limited.replaced(current, "cgroup pressure", witness)
        limited.health()
        require(
            str(helper) not in (group / "cgroup.procs").read_text().split(),
            "old helper survived",
        )
        events = run(
            "journalctl", "--user", "--no-pager", "--quiet", "-u", limited.name
        )
        require(
            "oom-kill" in events or "OOM killer" in events,
            "no kernel memory event in service journal",
        )
        print("manager journal confirmed cgroup OOM", flush=True)
        witness.health()
        require(
            status(witness.name)["MainPID"] == first["MainPID"], "other unit restarted"
        )
        require(status(witness.name)["NRestarts"] == "0", "other unit lost continuity")
        (witness.root / "stop").touch()
        wait_for(
            lambda: status(witness.name)["ActiveState"] == "inactive", "graceful stop"
        )
        time.sleep(0.6)
        require(
            status(witness.name)["ActiveState"] == "inactive", "planned stop restarted"
        )
        with socket.socket() as released:
            released.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            released.bind(("127.0.0.1", witness.port))
            released.listen(1)
        print("independent service retained its PID and honored shutdown", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--child", nargs=2, metavar=("UNIT", "DIRECTORY"), help=argparse.SUPPRESS
    )
    parser.add_argument("program", type=Path)
    args = parser.parse_args()
    program = args.program.resolve(strict=True)
    if args.child:
        worker_entry(args.child[0], program, Path(args.child[1]))
    else:
        with tempfile.TemporaryDirectory() as folder:
            exercise(program, Path(folder))
