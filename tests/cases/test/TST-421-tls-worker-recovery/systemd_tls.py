"""Opt-in exercise for a disposable systemd user manager. See spec/fault_containment.md."""

import argparse
import contextlib
import http.client
import os
import ssl
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "TST-420-service-memory-pressure")]
from systemd_recovery import CONTROL, Unit, exercise, require, run, status, wait_for
from verify import certificates, context, health, reject


class TlsUnit(Unit):
    def start(self):
        certificates(self.root, client=True)
        self.client = context(self.root)
        self.anonymous = context(self.root, authenticated=False)
        return super().start()

    def health(self):
        health(self.port, self.client)

    @contextlib.contextmanager
    def queued_request(self):
        # The old worker is already stopped. Put the ClientHello on the
        # actual connection before failure. Never reconnect or resend it.
        with (
            self.queued_connection() as raw,
            self.client.wrap_socket(
                raw, server_hostname="localhost", do_handshake_on_connect=False
            ) as peer,
        ):
            peer.setblocking(False)
            try:
                peer.do_handshake()
            except ssl.SSLWantReadError:
                require(peer.pending() == 0, "application data before handshake")
            else:
                raise AssertionError("handshake completed on a stopped worker")
            yield
            peer.settimeout(3)
            peer.do_handshake()
            peer.sendall(
                b"GET /healthz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
            )
            with http.client.HTTPResponse(peer) as response:
                response.begin()
                require(
                    response.status == 200 and b"test-worker" in response.read(),
                    "queued TLS connection failed",
                )
        before = status(self.name)
        reject(self.port, self.anonymous)
        self.health()
        require(
            status(self.name)["MainPID"] == before["MainPID"],
            "peer rejection restarted worker",
        )
        print(
            "queued ClientHello verified on same connection, anonymous rejected",
            flush=True,
        )


def paired_failure(base, program):
    require(os.getuid() != 0, "use the unprivileged fixture account")
    with contextlib.ExitStack() as cleanup:
        witness = TlsUnit(base, program)
        cleanup.callback(witness.stop)
        witness.start()
        first = status(witness.name)
        victim = TlsUnit(base, program)
        cleanup.callback(victim.stop)
        victim.start()
        # Keep the request stream busy for longer than the watchdog window.
        initial = status(victim.name)
        with contextlib.closing(
            http.client.HTTPSConnection(
                "127.0.0.1", victim.port, context=victim.client, timeout=3
            )
        ) as client:
            client.connect()
            connection = client.sock
            for _ in range(24):
                client.request("GET", "/healthz")
                response = client.getresponse()
                require(
                    response.status == 200 and b"test-worker" in response.read(),
                    "keep-alive request failed",
                )
                require(client.sock is connection, "unexpected keep-alive reconnect")
                time.sleep(0.14)
            client.request("GET", "/healthz", headers={"Connection": "close"})
            response = client.getresponse()
            require(
                response.status == 200 and b"test-worker" in response.read(),
                "keep-alive close failed",
            )
        after = status(victim.name)
        require(
            after["MainPID"] == initial["MainPID"]
            and int(after["WatchdogTimestampMonotonic"])
            > int(initial["WatchdogTimestampMonotonic"]),
            "no progress in active keep-alive loop",
        )
        print("keep-alive heartbeats confirmed", flush=True)

        with victim.queued_connection() as queued:
            # Remove only the disposable trust bundle needed by the replacement.
            (victim.root / "ca.pem").rename(victim.root / "unavailable.pem")
            victim.signal("KILL")

            def stopped():
                witness.health()
                current = status(victim.name)
                return current if current["ActiveState"] == "failed" else None

            failed = wait_for(stopped, "missing trust bundle did not stop replacement")
            require(
                failed["NFileDescriptorStore"] == "0" and failed["MainPID"] == "0",
                "failed service kept accepting",
            )
            try:
                reply = queued.recv(1)
            except ConnectionResetError:
                print("manager reset queued connection", flush=True)
            else:
                require(not reply, "unexpected response on abandoned connection")
        history = run(
            "journalctl", "--user", "--no-pager", "--quiet", "-u", victim.name
        )
        require(
            "Start request repeated too quickly" in history and "ca.pem" in history,
            "missing replacement failure evidence",
        )
        require(
            status(witness.name)["MainPID"] == first["MainPID"],
            "other service lost continuity",
        )
        (victim.root / "unavailable.pem").rename(victim.root / "ca.pem")
        run(*CONTROL, "reset-failed", victim.name)
        print(
            "failed replacement rejected missing CA, exhausted restart budget, released socket",
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("requires assertions")
    worker = args.program.resolve(strict=True)
    with tempfile.TemporaryDirectory() as folder:
        exercise(worker, Path(folder), unit_type=TlsUnit)
        paired_failure(Path(folder), worker)
