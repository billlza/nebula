"""Exercise listener and stream shutdown in a single hosted Nebula process."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def certificates(root: Path) -> None:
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
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:localhost,IP:127.0.0.1
""",
        encoding="utf-8",
    )
    req = ["openssl", "req", "-newkey", "rsa:2048", "-nodes", "-config", "cert.cnf"]
    for command in (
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
        [*req, "-subj", "/CN=localhost", "-keyout", "server.key", "-out", "server.csr"],
        [
            "openssl",
            "x509",
            "-req",
            "-in",
            "server.csr",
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
            "server",
            "-out",
            "server.pem",
        ],
    ):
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


packages = Path(os.environ["NEBULA_REPO_ROOT"]) / "official"
binary = os.environ["NEBULA_BINARY"]
root = Path("work/tls-active-close").resolve()
(root / "src").mkdir(parents=True)
shutil.copyfile(Path(__file__).with_name("main.nb"), root / "src/main.nb")
(root / "nebula.toml").write_text(
    f"""schema_version = 1

[package]
name = "tls-active-close"
version = "0.1.0"
entry = "src/main.nb"
src_dir = "src"

[dependencies]
tls = {{ path = {json.dumps((packages / "nebula-tls").as_posix(), ensure_ascii=False)} }}
tlss = {{ path = {json.dumps((packages / "nebula-tls-server").as_posix(), ensure_ascii=False)} }}
""",
    encoding="utf-8",
)
artifact = root / "out/tls-active-close"
for args in (
    ["fetch", "."],
    ["check", ".", "--profile", "deep", "--warnings-as-errors"],
    ["build", ".", "--out-dir", "out", "-o", str(artifact)],
):
    subprocess.run(
        [binary, *args], cwd=root, stdin=subprocess.DEVNULL, check=True, timeout=150
    )

# A failing case keeps its build sandbox. Keep the one-off private keys out of it.
with tempfile.TemporaryDirectory(dir=root) as temp:
    certificates(Path(temp))
    result = subprocess.run(
        [artifact],
        cwd=temp,
        stdin=subprocess.DEVNULL,
        check=False,
        stdout=subprocess.PIPE,
        text=True,
        timeout=15,
    )
expected = ["tls listener is closed", "tls listener is closed", "tls stream is closed"]
if result.returncode != 0 or result.stdout.splitlines() != expected:
    raise AssertionError(
        f"expected accept, timed accept and read errors {expected!r}, "
        f"got rc={result.returncode} with output {result.stdout!r}"
    )
print("tls-active-close-ok")
