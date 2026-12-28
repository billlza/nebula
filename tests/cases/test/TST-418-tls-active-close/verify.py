"""Exercise listener and stream shutdown in a single hosted Nebula process."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from tls_fixture import certificates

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
