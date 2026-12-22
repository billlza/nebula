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
    """#include <new>
void __test_exhaust_allocation() { throw std::bad_alloc(); }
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
    if not k.startswith(("NEBULA_", "WATCHDOG_", "NOTIFY_SOCKET"))
}
env.update(
    NEBULA_BIND_HOST="127.0.0.1",
    NEBULA_PORT=str(port),
    NEBULA_PANIC_TO_500="1",
    NEBULA_SHUTDOWN_FILE=str(sentinel),
)


def check_bad_config(flag, reason):
    result = subprocess.run(
        [program],
        check=False,
        capture_output=True,
        cwd=root,
        text=True,
        env=dict(env, NEBULA_SYSTEMD_WATCHDOG=flag),
        timeout=8,
    )
    assert result.returncode == 1 and reason in result.stdout, (
        result.stdout,
        result.stderr,
    )


check_bad_config("yes", "NEBULA_SYSTEMD_WATCHDOG expects 0 or 1")
check_bad_config("1", "watchdog owner" if sys.platform == "linux" else "requires Linux")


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
