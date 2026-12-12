"""Reserve a private loopback port, compile the client, then start the network clock."""

from __future__ import annotations

import os
import select
import socket
import ssl
import subprocess
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from workspace_command import nebula, print_completed, require_success

NETWORK_TIMEOUT = 60.0


@contextmanager
def reserved_listener() -> Iterator[socket.socket]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        yield listener


def expect_tls_rejection(
    ctx: ssl.SSLContext, connection: socket.socket, *, client_auth: bool
) -> None:
    try:
        with ctx.wrap_socket(connection, server_side=True) as tls:
            tls.settimeout(5 if client_auth else NETWORK_TIMEOUT)
            if tls.recv(4096):
                raise RuntimeError("rejected TLS peer sent application data")
    except ssl.SSLError as exc:
        reasons = (
            {"PEER_DID_NOT_RETURN_A_CERTIFICATE"}
            if client_auth
            else {
                "TLSV1_ALERT_UNKNOWN_CA",
                "SSLV3_ALERT_BAD_CERTIFICATE",
                "TLS_ALERT_BAD_CERTIFICATE",
            }
        )
        if exc.reason not in reasons:
            raise
        print(f"TLS rejection observed by fixture: {exc.reason}")
        return
    raise RuntimeError("TLS connection closed without the expected rejection")


def run_loopback_client(
    app: Path,
    listener: socket.socket,
    respond: Callable[[socket.socket], None],
) -> subprocess.CompletedProcess[str]:
    binary = os.environ["NEBULA_BINARY"]
    executable = Path("artifacts/loopback-client")
    for args in (("update", app), ("build", app, "--out", executable)):
        result = nebula(binary, *args)
        require_success(result, f"loopback client {args[0]}")
        print_completed(result)

    # Binding before compilation keeps the embedded port exclusive. Only the
    # verified, already-built client consumes the accept and I/O deadlines.
    listener.listen(1)
    listener.settimeout(NETWORK_TIMEOUT)
    with ThreadPoolExecutor(max_workers=1) as pool:
        client = pool.submit(
            nebula,
            binary,
            "run",
            app,
            "--run-gate",
            "none",
            "--no-build",
            "--out",
            executable,
            timeout_sec=NETWORK_TIMEOUT,
        )
        deadline = time.monotonic() + NETWORK_TIMEOUT
        while not select.select([listener], [], [], 0.1)[0]:
            if client.done():
                result = client.result()
                print_completed(result)
                raise RuntimeError(
                    f"client exited before connecting: rc={result.returncode}"
                )
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    "client did not connect to the loopback fixture in time"
                )
        connection, _ = listener.accept()
        with connection:
            connection.settimeout(NETWORK_TIMEOUT)
            respond(connection)
        result = client.result()
        require_success(result, "loopback client run")
        print_completed(result)
        return result
