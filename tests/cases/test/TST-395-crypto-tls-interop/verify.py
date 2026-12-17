"""Test the public Nebula TLS and AEAD APIs in one executable, over loopback."""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import socket
import ssl
import subprocess as sp
import tempfile
from pathlib import Path


def create_certs(root: Path) -> None:
    def openssl(*args: str) -> None:
        done = sp.run(
            ["openssl", *args],
            cwd=root,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
        if done.returncode:
            raise RuntimeError(done.stderr)

    (root / "ca.cnf").write_text("""[req]
prompt = no
distinguished_name = dn
x509_extensions = root_ext
[dn]
CN = Nebula test CA
[root_ext]
basicConstraints = critical,CA:true
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
[ca]
default_ca = local
[local]
database = index
serial = serial
new_certs_dir = .
certificate = ca.pem
private_key = ca.key
default_days = 2
default_md = sha256
unique_subject = no
policy = local_policy
[local_policy]
commonName = supplied
[server]
basicConstraints = critical,CA:false
subjectAltName = DNS:localhost,IP:127.0.0.1
keyUsage = critical,digitalSignature
extendedKeyUsage = serverAuth
[client]
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature
extendedKeyUsage = clientAuth
""")
    (root / "index").write_text("")
    (root / "serial").write_text("1000\n")
    openssl(
        "req",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-x509",
        "-days",
        "3",
        "-config",
        "ca.cnf",
        "-out",
        "ca.pem",
        "-keyout",
        "ca.key",
    )
    now = dt.datetime.now(dt.UTC)

    def day(offset):
        return (now + dt.timedelta(days=offset)).strftime("%Y%m%d%H%M%SZ")

    for name in ("rsa", "ec", "client"):
        key = (
            ["rsa:2048"]
            if name == "rsa"
            else ["ec", "-pkeyopt", "ec_paramgen_curve:prime256v1"]
        )
        openssl(
            "req",
            "-newkey",
            *key,
            "-nodes",
            "-subj",
            f"/CN={name}.local",
            "-out",
            name + ".csr",
            "-keyout",
            name + ".key",
        )
        openssl(
            "ca",
            "-batch",
            "-notext",
            "-config",
            "ca.cnf",
            "-in",
            name + ".csr",
            "-out",
            name + ".pem",
            "-extensions",
            "client" if name == "client" else "server",
        )
    for name, start, end in [("expired", -3, -1), ("future", 1, 2)]:
        openssl(
            "ca",
            "-batch",
            "-notext",
            "-config",
            "ca.cnf",
            "-in",
            "rsa.csr",
            "-out",
            name + ".pem",
            "-extensions",
            "server",
            "-startdate",
            day(start),
            "-enddate",
            day(end),
        )


def run(root: Path, packages: Path, binary: Path) -> None:
    (root / "src").mkdir()
    (root / "src/main.nb").write_bytes(
        Path(__file__).with_name("client.nb").read_bytes()
    )
    (root / "nebula.toml").write_text(f"""schema_version = 1
[package]
name = "tls-aead-contract"
version = "0.1.0"
entry = "src/main.nb"
src_dir = "src"
[dependencies]
crypto = {{path = {json.dumps(str(packages / "nebula-crypto"), ensure_ascii=False)}}}
tls = {{path = {json.dumps(str(packages / "nebula-tls"), ensure_ascii=False)}}}
""", encoding="utf-8")
    artifact = root / "out/contract"
    for args in [
        ["fetch", "."],
        ["build", ".", "--out-dir", "out", "-o", str(artifact)],
    ]:
        done = sp.run(
            [binary, *args],
            cwd=root,
            text=True,
            capture_output=True,
            check=False,
            timeout=300,
        )
        if done.returncode:
            raise RuntimeError(done.stdout + done.stderr)
    create_certs(root)

    def test(
        label: str,
        version: int,
        cert: str,
        *,
        ok: bool,
        host="localhost",
        mtls=False,
        client_version=None,
        present_identity=False,
        full_record=False,
    ) -> None:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ctx.maximum_version = getattr(
            ssl.TLSVersion, "TLSv1_" + str(version - 10)
        )
        ctx.set_alpn_protocols(["h2"])
        if version == 12:
            ctx.set_ciphers(
                "ECDHE-" + ("ECDSA" if cert == "ec" else "RSA") + "-AES128-GCM-SHA256"
            )
        key = "ec" if cert == "ec" else "rsa"
        ctx.load_cert_chain(root / (cert + ".pem"), root / (key + ".key"))
        if mtls:
            ctx.verify_mode = ssl.CERT_REQUIRED
            ctx.load_verify_locations(cafile=str(root / "ca.pem"))
        sni = []

        def record_sni(sock, name, context):
            sni.append(name)

        ctx.set_servername_callback(record_sni)

        def fingerprint(path: Path) -> str:
            return hashlib.sha256(
                ssl.PEM_cert_to_DER_cert(path.read_text())
            ).hexdigest()

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            sock.settimeout(10)

            def serve():
                raw, _ = sock.accept()
                with raw:
                    raw.settimeout(10)
                    try:
                        with ctx.wrap_socket(raw, server_side=True) as peer:
                            if mtls and present_identity:
                                actual = hashlib.sha256(
                                    peer.getpeercert(binary_form=True)
                                ).hexdigest()
                                expected = fingerprint(root / "client.pem")
                                if actual != expected:
                                    raise AssertionError(
                                        f"{label} client certificate mismatch"
                                    )
                            if peer.selected_alpn_protocol() != "h2":
                                raise AssertionError(f"{label} expected h2")
                            if peer.version() != f"TLSv1.{version - 10}":
                                raise AssertionError(
                                    f"{label} unexpected negotiated version"
                                )
                            received = peer.recv(1024)
                            if received == b"hello":
                                # A TLS record can be larger than the application read buffer.
                                data = b"0123456789abcdef" * 1024 if full_record else b"loopback-ok"
                                peer.sendall(data)
                            return received
                    except ssl.SSLError as exc:
                        if ok:
                            raise
                        return type(exc).__name__

            env = dict(
                os.environ,
                TLS_PROTOCOL=str(client_version or version),
                SERVER_PORT=str(sock.getsockname()[1]),
                EXPECTED_NAME=host,
            )
            env.pop("VERIFY_FULL_RECORD", None)
            if full_record:
                env["VERIFY_FULL_RECORD"] = "1"
            env.pop("PRESENT_IDENTITY", None)
            if present_identity:
                env["PRESENT_IDENTITY"] = "1"
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                reply = pool.submit(serve)
                output = sp.run(
                    [artifact],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=True,
                )
                result = reply.result(timeout=12)
        lines = output.stdout.splitlines()
        if not lines or lines[0] != "aead-ok":
            raise AssertionError(f"{label} AEAD contract failed {lines[:1]}")
        if ok:
            if result != b"hello" or sni != [host]:
                raise AssertionError((label, result, sni))
            marker = "full-record-ok" if full_record else "loopback-ok"
            if lines[2:] != [f"TLSv1.{version - 10}", "h2", marker]:
                raise AssertionError((label, lines[2:]))
            info = json.loads(lines[1])
            expected = fingerprint(root / (cert + ".pem"))
            if info["verified"] is not True:
                raise AssertionError(f"{label} peer unverified")
            if (
                info["fingerprint_sha256"] != expected
                or info["chain"][0]["fingerprint_sha256"] != expected
            ):
                raise AssertionError(f"{label} server certificate mismatch")
            if info["san_claims"]["dns_names"] != ["localhost"]:
                raise AssertionError(f"{label} unexpected DNS names")
            if info["san_claims"]["ip_addresses"] != ["127.0.0.1"]:
                raise AssertionError(f"{label} unexpected IP addresses")
        else:
            if len(lines) != 2 or not lines[1].startswith("tls handshake failed:"):
                raise AssertionError((label, lines[2:], result))
            if isinstance(result, bytes) and result:
                raise AssertionError(f"{label} application bytes reached the server")
        print(f"PASS {label}", flush=True)

    print("OpenSSL peer:", ssl.OPENSSL_VERSION, flush=True)
    test(
        "TLS 1.2 ECDHE-RSA + AEAD KAT, changed tag/AAD and empty plaintext",
        12,
        "rsa",
        ok=True,
    )
    test(
        "TLS 1.2 ECDHE-ECDSA + h2 + SNI + X.509 fingerprint and SAN", 12, "ec", ok=True
    )
    test("TLS 1.3 ECDSA + h2 + SNI + X.509 fingerprint and SAN", 13, "ec", ok=True)
    test(
        "TLS 1.2 mTLS with ECDSA client identity",
        12,
        "rsa",
        ok=True,
        mtls=True,
        present_identity=True,
    )
    test(
        "TLS 1.3 mTLS with ECDSA client identity",
        13,
        "rsa",
        ok=True,
        mtls=True,
        present_identity=True,
    )
    test("TLS 1.2 receives a full record in 4 KiB reads", 12, "rsa", ok=True, full_record=True)
    test("TLS 1.3 receives a full record in 4 KiB reads", 13, "ec", ok=True, full_record=True)
    test("TLS 1.2 rejects missing client identity", 12, "rsa", ok=False, mtls=True)
    test(
        "TLS 1.2 only rejects a TLS 1.3 only peer",
        13,
        "rsa",
        ok=False,
        client_version=12,
    )
    test(
        "TLS 1.3 only rejects a TLS 1.2 only peer",
        12,
        "rsa",
        ok=False,
        client_version=13,
    )
    test(
        "TLS 1.2 rejects wrong hostname", 12, "rsa", ok=False, host="elsewhere.invalid"
    )
    test("TLS 1.3 rejects expired leaf", 13, "expired", ok=False)
    test("TLS 1.2 rejects future leaf", 12, "future", ok=False)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="tls-aead-", dir="work") as temp:
        run(
            Path(temp).resolve(),
            Path(os.environ["NEBULA_REPO_ROOT"]) / "official",
            Path(os.environ["NEBULA_BINARY"]),
        )
