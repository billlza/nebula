"""Exercise the internal service TLS adapter with an ephemeral CA and worker."""

import contextlib
import http.client
import json
import os
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from tls_fixture import certificates


def build():
    packages = Path(os.environ["NEBULA_REPO_ROOT"]) / "official"
    root = Path("work/tls-worker").resolve()
    (root / "src").mkdir(parents=True)
    shutil.copyfile(Path(__file__).with_name("main.nb"), root / "src/main.nb")
    (root / "pressure.cpp").write_text(
        "#include <new>\nvoid __test_exhaust_allocation() { throw std::bad_alloc(); }\n"
    )
    (root / "nebula.toml").write_text(
        f"""schema_version = 1
[package]
name = "tls-worker"
version = "0.1.0"
entry = "src/main.nb"
src_dir = "src"
host_cxx = ["pressure.cpp"]
[dependencies]
service = {{ path = {json.dumps((packages / "nebula-service").as_posix(), ensure_ascii=False)} }}
tlss = {{ path = {json.dumps((packages / "nebula-tls-server").as_posix(), ensure_ascii=False)} }}
tls = {{ path = {json.dumps((packages / "nebula-tls").as_posix(), ensure_ascii=False)} }}
"""
    )
    program = root / "worker"
    for args in (
        ["fetch", "."],
        ["check", ".", "--profile", "deep", "--warnings-as-errors"],
        ["build", ".", "--out-dir", "out", "-o", str(program), "--emit-cpp"],
    ):
        subprocess.run(
            [os.environ["NEBULA_BINARY"], *args],
            cwd=root,
            check=True,
            stdin=subprocess.DEVNULL,
            timeout=150,
        )
    return program


def context(root, *, authenticated=True):
    client = ssl.create_default_context(cafile=str(root / "ca.pem"))
    if authenticated:
        client.load_cert_chain(root / "client.pem", root / "client.key")
    return client


def health(port, client, path="/healthz"):
    with contextlib.closing(
        http.client.HTTPSConnection("127.0.0.1", port, timeout=3, context=client)
    ) as conn:
        conn.request("GET", path, headers={"Connection": "close"})
        reply = conn.getresponse()
        payload = json.loads(reply.read())
        assert reply.status == 200 and payload["service"] == "test-worker", payload


def reject(port, client):
    try:
        health(port, client)
    except (
        ssl.SSLError,
        ConnectionResetError,
        BrokenPipeError,
        http.client.RemoteDisconnected,
    ):
        return
    raise AssertionError("missing client certificate accepted")


def environment(root):
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(
            ("NEBULA_", "WATCHDOG_", "NOTIFY_SOCKET", "LISTEN_", "FDSTORE")
        )
    }
    return dict(
        env,
        NEBULA_BIND_HOST="127.0.0.1",
        NEBULA_PORT="0",
        NEBULA_SHUTDOWN_FILE=str(root / "stop"),
        NEBULA_DRAIN_POLL_MS="25",
        NEBULA_REQUEST_TIMEOUT_MS="300",
        NEBULA_PANIC_TO_500="1",
    )


@contextlib.contextmanager
def running(program, root, **options):
    log = root / "events.log"
    with (
        log.open("w") as events,
        subprocess.Popen(
            [program],
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=events,
            text=True,
            env=dict(environment(root), **options),
        ) as worker,
    ):
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                for line in log.read_text().splitlines(keepends=True):
                    if line.endswith("\n") and "listener_bound" in line:
                        port = json.loads(line[line.index("{") :])["port"]
                        yield worker, port, log
                        return
                if worker.poll() is not None:
                    raise AssertionError(worker.communicate(timeout=1))
                time.sleep(0.01)
            raise TimeoutError("worker did not bind")
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait(timeout=5)


def check_config(program, root):
    for options, reason in (
        ({"NEBULA_SYSTEMD_WATCHDOG": "invalid"}, "WATCHDOG expects 0 or 1"),
        ({"NEBULA_SYSTEMD_FDSTORE": "invalid"}, "FDSTORE expects 0 or 1"),
        (
            {"NEBULA_SYSTEMD_WATCHDOG": "1"},
            "watchdog owner" if sys.platform == "linux" else "requires Linux",
        ),
    ):
        result = subprocess.run(
            [program],
            cwd=root,
            env=dict(environment(root), **options),
            text=True,
            timeout=5,
            capture_output=True,
            check=False,
        )
        assert result.returncode == 1 and reason in result.stdout, result
    if sys.platform != "linux":
        return
    # The HTTP descriptor must never be adopted as the TLS listener, even
    # with a matching address. With a valid handoff, reject a watchdog
    # large enough only for polling, request, handler and response deadlines.
    helper = """
import os, socket, sys
with socket.socket() as sock:
    sock.bind(("127.0.0.1",0))
    sock.listen(1)
    sock.setblocking(False)
    if sock.fileno() != 3:
        os.dup2(sock.fileno(), 3)
    os.set_inheritable(3,True)
    owner=str(os.getpid())
    os.environ.update(
        NEBULA_PORT=str(sock.getsockname()[1]), NEBULA_SYSTEMD_WATCHDOG="1",
        NEBULA_SYSTEMD_FDSTORE="1", NEBULA_HANDLER_TIMEOUT_MS="200",
        NEBULA_WRITE_TIMEOUT_MS="200", FDSTORE="1", LISTEN_PID=owner,
        LISTEN_FDS="1", LISTEN_FDNAMES=sys.argv[1], WATCHDOG_PID=owner,
        WATCHDOG_USEC="2400000",
    )
    os.execv(sys.argv[2],[sys.argv[2]])
"""
    for name, reason in (
        ("nebula-http", "invalid systemd listener"),
        ("nebula-tls", "watchdog window is too short"),
    ):
        result = subprocess.run(
            [sys.executable, "-I", "-c", helper, name, program],
            cwd=root,
            env=environment(root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        assert result.returncode == 1 and reason in result.stdout, result
        assert ("listener_bound" in result.stderr) == (name == "nebula-tls"), result


def no_reply(peer):
    try:
        reply = peer.recv(1024)
    except ConnectionResetError:
        return
    assert not reply or reply[0] == 21, (
        "unexpected application data on rejected session"
    )


def disconnected_request(root, port, client):
    with (
        socket.create_connection(("127.0.0.1", port), timeout=3) as raw,
        client.wrap_socket(raw, server_hostname="localhost") as peer,
    ):
        peer.sendall(
            b"POST /once HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        )
        deadline = time.monotonic() + 3
        while not (root / "attempts").is_file():
            if time.monotonic() >= deadline:
                raise TimeoutError("the handler did not record the side effect")
            time.sleep(0.005)
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))


def exercise(program, root):
    certificates(root, client=True)
    check_config(program, root)
    good = context(root)
    anonymous = context(root, authenticated=False)
    untrusted = root / "other"
    untrusted.mkdir()
    certificates(untrusted, client=True)
    wrong = context(root, authenticated=False)
    wrong.load_cert_chain(untrusted / "client.pem", untrusted / "client.key")
    with running(program, root) as (worker, port, log):
        health(port, good)
        for invalid in (anonymous, wrong):
            reject(port, invalid)
            health(port, good)
        with socket.create_connection(("127.0.0.1", port), timeout=3) as plain:
            plain.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")
            no_reply(plain)
        health(port, good)
        # A peer that sends nothing must lose its accepted socket. A
        # subsequent healthy client must not need the first peer to close.
        with socket.create_connection(("127.0.0.1", port), timeout=3) as silent:
            start = time.monotonic()
            no_reply(silent)
            elapsed = time.monotonic() - start
            assert elapsed >= 0.24, "handshake incorrectly used the short idle poll"
            health(port, good)
        disconnected_request(root, port, good)
        health(port, good)
        assert worker.poll() is None
        assert (root / "attempts").read_text() == "first"
        with socket.create_connection(("127.0.0.1", port), timeout=3) as pending:
            # Send a real ClientHello. Receipt of the first handshake byte
            # proves that accept completed. Withhold the client's next flight.
            output = ssl.MemoryBIO()
            state = good.wrap_bio(ssl.MemoryBIO(), output, server_hostname="localhost")
            try:
                state.do_handshake()
            except ssl.SSLWantReadError:
                hello = output.read()
            else:
                raise AssertionError("missing ClientHello")
            pending.sendall(hello)
            assert pending.recv(1) == b"\x16"
            with socket.create_connection(("127.0.0.1", port), timeout=3) as queued:
                queued.sendall(hello)
                (root / "stop").touch()
                (root / "stop").touch()
                out, _ = worker.communicate(timeout=4)
                no_reply(queued)
        events = [
            json.loads(line[line.index("{") :])
            for line in log.read_text().splitlines()
            if "{" in line
        ]
        failures = [
            e["message"] for e in events if e.get("event") == "tls_handshake_failed"
        ]
        assert failures.count("handshake rejected") == 3, failures
        assert failures.count("handshake timed out") == 2, failures
        assert sum(e.get("event") == "write_response_failed" for e in events) == 1, (
            events
        )
        assert worker.returncode == 0 and out.strip() == "6", (worker.returncode, out)
        print(
            "authenticated responses",
            out.strip(),
            "isolated handshakes",
            failures,
            "idle ms",
            round(elapsed * 1000),
        )
    (root / "stop").unlink()
    with running(program, root) as (worker, port, log):
        try:
            health(port, good, "/allocation")
        except (http.client.RemoteDisconnected, ConnectionResetError, ssl.SSLEOFError):
            worker.wait(timeout=5)
        else:
            raise AssertionError("allocation failure produced a response")
        assert worker.returncode == 71 and "memory allocation failed" in log.read_text()
    print("tls-worker-recovery-ok")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("requires assertions")
    program = build()
    with tempfile.TemporaryDirectory() as directory:
        exercise(program, Path(directory))
