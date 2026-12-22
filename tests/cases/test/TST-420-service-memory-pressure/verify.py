"""Run a real service with panic recovery enabled and a failing allocator."""

import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

root = Path("work/service-pressure").resolve()
binary = os.environ["NEBULA_BINARY"]
service = Path(os.environ["NEBULA_REPO_ROOT"]) / "official/nebula-service"
(root / "src").mkdir(parents=True)
shutil.copyfile(Path(__file__).with_name("main.nb"), root / "src/main.nb")
(root / "pressure.cpp").write_text(
    """#include <cstdlib>
#include <new>
void __test_exhaust_allocation() {
  if (std::atexit([] { std::_Exit(99); }) != 0) std::_Exit(98);
  throw std::bad_alloc();
}
""",
    encoding="utf-8",
)
(root / "nebula.toml").write_text(
    f"""schema_version = 1
[package]
name = "service-pressure"
version = "0.1.0"
entry = "src/main.nb"
src_dir = "src"
host_cxx = ["pressure.cpp"]
[dependencies]
service = {{ path = {json.dumps(service.as_posix(), ensure_ascii=False)} }}
""",
    encoding="utf-8",
)
program = root / ("worker.exe" if os.name == "nt" else "worker")
for cmd in (
    ["fetch", "."],
    ["check", ".", "--profile", "deep", "--warnings-as-errors"],
    ["build", ".", "--out-dir", "out", "-o", str(program), "--emit-cpp"],
):
    subprocess.run(
        [binary, *cmd], cwd=root, stdin=subprocess.DEVNULL, timeout=120, check=True
    )

with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
sentinel = root / "stop"
env = {
    k: v
    for k, v in os.environ.items()
    if not k.startswith(("NEBULA_", "WATCHDOG_", "NOTIFY_SOCKET", "LISTEN_", "FDSTORE"))
}
env.update(
    NEBULA_BIND_HOST="127.0.0.1",
    NEBULA_PORT=str(port),
    NEBULA_PANIC_TO_500="1",
    NEBULA_SHUTDOWN_FILE=str(sentinel),
)


def check_bad_config(flag, reason, **extra):
    result = subprocess.run(
        [program],
        check=False,
        capture_output=True,
        cwd=root,
        text=True,
        env=dict(env, NEBULA_SYSTEMD_WATCHDOG=flag, **extra),
        timeout=8,
    )
    assert result.returncode == 1 and reason in result.stdout, (
        result.stdout,
        result.stderr,
    )


check_bad_config("yes", "NEBULA_SYSTEMD_WATCHDOG expects 0 or 1")
check_bad_config("1", "watchdog owner" if sys.platform == "linux" else "requires Linux")


check_bad_config(
    "0", "NEBULA_SYSTEMD_FDSTORE expects 0 or 1", NEBULA_SYSTEMD_FDSTORE="yes"
)
check_bad_config(
    "1",
    "main watchdog process and one slot"
    if sys.platform == "linux"
    else "requires Linux",
    NEBULA_SYSTEMD_FDSTORE="1",
)


def check_inheritance():
    # Exercise exec with a real fd 3 in the fixture, without changing
    # descriptors in the test runner. No cgroup or manager is needed here.
    helper = """
import os, socket, sys
kind, program = sys.argv[1:]
with socket.socket() as listener:
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.setblocking(False)
    if listener.fileno() != 3:
        os.dup2(listener.fileno(), 3)
    os.set_inheritable(3, True)
    owner = str(os.getpid())
    port = listener.getsockname()[1]
    os.environ.update(
        NEBULA_PORT=str(port if kind != "endpoint" else port % 65535 + 1),
        LISTEN_PID=owner if kind != "owner" else "0",
        LISTEN_FDS="1" if kind != "count" else "2",
        LISTEN_FDNAMES="nebula-http" if kind != "name" else "other",
        FDSTORE="1", WATCHDOG_PID=owner, WATCHDOG_USEC="1",
    )
    os.execv(program, [program])
"""
    for kind, reason in (
        ("owner", "invalid systemd listener"),
        ("name", "invalid systemd listener"),
        ("count", "invalid systemd listener"),
        ("endpoint", "does not match"),
        ("disabled", "unexpected systemd listener"),
        ("valid", "watchdog window is too short"),
    ):
        result = subprocess.run(
            [sys.executable, "-I", "-c", helper, kind, program],
            cwd=root,
            env=dict(
                env,
                NEBULA_SYSTEMD_WATCHDOG="1",
                NEBULA_SYSTEMD_FDSTORE="0" if kind == "disabled" else "1",
            ),
            timeout=8,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 1 and reason in result.stdout, (
            kind,
            result.stdout,
            result.stderr,
        )
        assert ("listener_bound" in result.stderr) == (kind == "valid"), kind


if sys.platform == "linux":
    check_inheritance()


def request(path):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        client.request("GET", path)
        reply = client.getresponse()
        reply.read()
        return reply.status
    finally:
        client.close()


def exercise(fail):
    with subprocess.Popen(
        [program],
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as worker:
        try:
            deadline = time.monotonic() + 8
            while True:
                try:
                    assert request("/healthz") == 200
                    break
                except ConnectionRefusedError:
                    if worker.poll() is not None or time.monotonic() > deadline:
                        raise
                    time.sleep(0.03)
            if fail:
                try:
                    status = request("/allocation")
                except (http.client.RemoteDisconnected, ConnectionResetError):
                    worker.wait(timeout=7)
                else:
                    raise AssertionError(f"allocation failure returned HTTP {status}")
            else:
                sentinel.touch()
            out, err = worker.communicate(timeout=7)
            assert worker.returncode == (71 if fail else 0), (out, err)
            assert ("nebula: memory allocation failed" in err) == fail, err
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait(timeout=5)


exercise(True)
exercise(False)
print("TST-420-service-memory-pressure-ok")
