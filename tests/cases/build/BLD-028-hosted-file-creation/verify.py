from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

binary = Path(os.environ["NEBULA_BINARY"]).resolve(strict=True)
source = Path("work") / "private_sources.nb"
source.write_text(
    'fn main() -> Void {\n  print("hosted-source-ok")\n}\n', encoding="utf-8"
)
artifact = Path("artifacts") / "private_sources.out"
generated = Path("generated_cpp") / "private_sources.cpp"
metadata = artifact.with_name(artifact.name + ".nebmeta")
outputs = (generated, metadata, artifact)

for command in ("build", "run"):
    for path in outputs:
        path.unlink(missing_ok=True)
    args = [binary, command, source, "-o", artifact]
    if command == "run":
        args.extend(["--run-gate", "none"])
    result = subprocess.run(
        args,
        capture_output=True,
        check=False,
        text=True,
        timeout=120,
        umask=0o002 if os.name != "nt" else -1,
    )
    if result.returncode != 0:
        raise SystemExit(
            f"{command} failed ({result.returncode})\n{result.stdout}\n{result.stderr}"
        )
    if command == "run" and "hosted-source-ok" not in result.stdout.splitlines():
        raise SystemExit(f"generated code did not run: {result.stdout}")
    for path in outputs:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
            raise SystemExit(f"missing or invalid generated output: {path}")
        if os.name != "nt" and info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise SystemExit(
                f"non-owner writable output: {path} ({stat.filemode(info.st_mode)})"
            )


def check_created_paths(root: Path, mask: int) -> None:
    for path in (root, *root.rglob("*")):
        info = path.lstat()
        if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            raise SystemExit(f"unexpected generated entry: {path}")
        if os.name != "nt" and info.st_mode & (stat.S_IWGRP | stat.S_IWOTH | mask):
            raise SystemExit(f"unexpected permissions on {path}: {stat.filemode(info.st_mode)}")


def invoke(args: list[str | Path], mask: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [binary, *args],
        capture_output=True,
        check=False,
        text=True,
        timeout=120,
        umask=mask if os.name != "nt" else -1,
    )


# The default sandbox folders already exist. Exercise the other path where
# the compiler itself has to create several missing parent directories.
for command, mask in (("build", 0o002), ("run", 0o000)):
    folder = Path("work") / f"fresh-{command}"
    target = folder / "nested" / "bin" / "demo.out"
    generated_dir = folder / "nested" / "cpp"
    invocation: list[str | Path] = [command, source, "--out-dir", generated_dir, "-o", target]
    if command == "run":
        invocation.extend(["--run-gate", "none"])
    result = invoke(invocation, mask)
    if result.returncode:
        raise SystemExit(f"fresh {command} failed ({result.returncode}): {result.stderr}")
    if command == "run" and "hosted-source-ok" not in result.stdout.splitlines():
        raise SystemExit(f"fresh generated code did not run: {result.stdout}")
    for path in (generated_dir / "private_sources.cpp", target, target.with_suffix(".out.nebmeta")):
        if not path.is_file() or path.stat().st_size == 0:
            raise SystemExit(f"missing generated output: {path}")
    check_created_paths(folder, mask)

for mask in (0o002, 0o077):
    project = Path("work") / f"new-{mask}"
    result = invoke(["new", project, "--template", "cli"], mask)
    if result.returncode:
        raise SystemExit(f"new failed ({result.returncode}): {result.stderr}")
    check_created_paths(project, mask)
    manifest = project / "nebula.toml"
    previous = manifest.read_bytes()
    result = invoke(["new", project, "--template", "cli"], mask)
    if result.returncode != 1 or "not empty" not in result.stderr or manifest.read_bytes() != previous:
        raise SystemExit(f"new did not protect an existing project: {result.stderr}")

if os.name != "nt":
    # An unsafe directory provided by the caller must still be rejected.
    # These fixtures are below the runner's owner-only work directory.
    unsafe = Path("work") / "existing-unsafe"
    previous_mask = os.umask(0)
    try:
        unsafe.mkdir(mode=0o777)
    finally:
        os.umask(previous_mask)
    before = unsafe.lstat()
    if not before.st_mode & stat.S_IWOTH:
        raise SystemExit("unsafe fixture is missing world write access")
    result = invoke(["build", source, "--out-dir", unsafe], 0o077)
    if result.returncode != 1 or "NBL-CLI-ARTIFACT-PATH" not in result.stderr:
        raise SystemExit(f"expected untrusted output rejection: {result.stderr}")
    after = unsafe.lstat()
    if not os.path.samestat(before, after) or before.st_mode != after.st_mode or any(unsafe.iterdir()):
        raise SystemExit("compiler modified an existing unsafe directory")

print("hosted source modes verified")
