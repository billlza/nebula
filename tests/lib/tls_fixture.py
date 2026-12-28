"""Generate short-lived identities in a private test directory."""

import subprocess
from pathlib import Path


def certificates(root: Path, *, client: bool = False) -> None:
    (root / "cert.cnf").write_text(
        """[req]
distinguished_name = subject
[subject]
[ca]
basicConstraints = critical,CA:true
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
[server]
basicConstraints = critical,CA:false
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:localhost,IP:127.0.0.1
[client]
basicConstraints = critical,CA:false
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
keyUsage = critical,digitalSignature
extendedKeyUsage = clientAuth
""",
        encoding="utf-8",
    )
    req = ["openssl", "req", "-newkey", "rsa:2048", "-nodes", "-config", "cert.cnf"]
    commands = [
        [
            *req,
            "-x509",
            "-days",
            "2",
            "-extensions",
            "ca",
            "-subj",
            "/CN=Test CA",
            "-keyout",
            "ca.key",
            "-out",
            "ca.pem",
        ],
    ]
    for name in ("server", "client") if client else ("server",):
        subject = "localhost" if name == "server" else "test-client"
        commands.extend(
            [
                [
                    *req,
                    "-subj",
                    f"/CN={subject}",
                    "-keyout",
                    f"{name}.key",
                    "-out",
                    f"{name}.csr",
                ],
                [
                    "openssl",
                    "x509",
                    "-req",
                    "-in",
                    f"{name}.csr",
                    "-CA",
                    "ca.pem",
                    "-CAkey",
                    "ca.key",
                    "-CAcreateserial",
                    "-days",
                    "2",
                    "-sha256",
                    "-extfile",
                    "cert.cnf",
                    "-extensions",
                    name,
                    "-out",
                    f"{name}.pem",
                ],
            ]
        )
    for command in commands:
        done = subprocess.run(
            command,
            cwd=root,
            stdin=subprocess.DEVNULL,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if done.returncode:
            raise RuntimeError(
                f"openssl {command[1]} failed ({done.returncode}): {done.stderr}"
            )
