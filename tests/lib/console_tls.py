"""Darwin console checks with an ephemeral loopback TLS proxy and a real service."""

from __future__ import annotations

import secrets
import socket
import ssl
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from release_activity import running
from release_control_plane_workspace import http_request
from release_review import publish, review


def test_pki(root: Path, address: str) -> ssl.SSLContext:
    # Private to this case. Do not install roots in a system or user keychain.
    (root / "ca.cnf").write_text("""[req]
distinguished_name = dn
x509_extensions = ca
prompt = no
[dn]
CN = Console Test CA
[ca]
basicConstraints = critical,CA:true
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
""")
    (root / "server.cnf").write_text(f"""[req]
distinguished_name = dn
prompt = no
[dn]
CN = local test proxy
[server]
subjectAltName = IP:{address}
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
""")

    def openssl(*args):
        subprocess.run(
            ["openssl", *args], cwd=root, check=True, timeout=20, capture_output=True
        )

    openssl(
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        "ca.key",
        "-out",
        "ca.pem",
        "-days",
        "2",
        "-config",
        "ca.cnf",
        "-sha256",
    )
    openssl(
        "req",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        "server.key",
        "-out",
        "server.csr",
        "-config",
        "server.cnf",
        "-sha256",
    )
    openssl(
        "x509",
        "-req",
        "-in",
        "server.csr",
        "-CA",
        "ca.pem",
        "-CAkey",
        "ca.key",
        "-CAcreateserial",
        "-out",
        "server.pem",
        "-days",
        "1",
        "-sha256",
        "-extensions",
        "server",
        "-extfile",
        "server.cnf",
    )
    openssl("x509", "-in", "ca.pem", "-outform", "DER", "-out", "ca.der")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(root / "server.pem", root / "server.key")
    return context


@contextmanager
def local_proxy(root: Path, port: int, address="127.0.0.1"):
    log = []

    class Proxy(BaseHTTPRequestHandler):
        def log_request(self, code="-", size="-"):
            # Record only method, path and status, never headers or bodies.
            log.append((self.command, self.path, str(code)))

        def forward(self):
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 2048:
                self.send_error(413)
                return
            payload = self.rfile.read(length) if length else None
            headers = {
                k: self.headers[k]
                for k in ("Authorization", "If-Match", "Content-Type")
                if k in self.headers
            }
            if self.path in ("/readyz", "/healthz") and "Authorization" in headers:
                self.send_error(403)
                return
            status, body, _ = http_request(
                "127.0.0.1",
                port,
                self.command,
                self.path,
                body=payload,
                headers=headers,
            )
            # Lose only the acknowledgement, after the actual decision committed.
            if (
                self.path == "/v1/releases/candidate/stable/review"
                and self.command == "POST"
                and status == 200
            ):
                status, body = 502, ""
            data = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = forward
        do_POST = forward

    context = test_pki(root, address)
    with ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            yield server.server_port, log
        finally:
            server.shutdown()
            worker.join(timeout=5)
            assert not worker.is_alive()


def run_console(service: Path, root: Path, repo: Path, port: int, token: str):
    with tempfile.TemporaryDirectory(dir=root) as temp:
        folder = Path(temp).resolve()
        env = {
            "APP_AUTH_REQUIRED": "1",
            "APP_STATE_DIR": str(folder / "state"),
            **{
                f"APP_{k}_TOKEN": secrets.token_hex(22)
                for k in ("ADMIN", "WRITE", "READ")
            },
        }
        with running(service, env) as upstream:
            for app in ("nebula", "candidate"):
                publish(upstream, env["APP_WRITE_TOKEN"], app, 1)
            wrong = folder / "wrong-host"
            wrong.mkdir()
            with (
                local_proxy(folder, upstream) as (secure, log),
                local_proxy(wrong, upstream, "127.0.0.2") as (mismatch, bad_log),
                socket.socket() as offline,
            ):
                offline.bind(("127.0.0.1", 0))
                subprocess.run(
                    [
                        "bash",
                        repo
                        / "examples/release_control_plane_workspace/console/check.sh",
                        str(port),
                        str(folder),
                        str(secure),
                        str(folder / "ca.der"),
                        str((root / "restore.json").resolve()),
                    ],
                    input="\n".join(
                        (
                            token,
                            env["APP_READ_TOKEN"],
                            env["APP_ADMIN_TOKEN"],
                            str(mismatch),
                            str(offline.getsockname()[1]),
                        )
                    )
                    + "\n",
                    text=True,
                    check=True,
                    timeout=180,
                )
            assert not bad_log, "request reached the wrong server identity"
            assert [row[2] for row in log if row[0] == "POST"] == ["200", "409", "502"]
            assert (
                review(upstream, env["APP_READ_TOKEN"])["entry"]["decision"]
                == "approved"
            )
            page = review(upstream, env["APP_READ_TOKEN"], "candidate")
            assert page["entry"]["decision"] == "rejected"
            print("release-console-tls-and-receipts-ok")
