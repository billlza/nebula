"""Run the CLI with the supervision policy, actual compiler outputs and a real child."""

import os
import stat
import subprocess
import sys
import time
from pathlib import Path

binary = os.environ["NEBULA_BINARY"]
root = Path("work/repeated").resolve()
root.mkdir(parents=True)
source = root / "main.nb"
out = root / "out"
out.mkdir(0o700)
artifact = out / "worker"
metadata = out / "worker.nebmeta"
storage = out / ".nebula-run"
cache = storage / ".worker.nebula-run-auto-v1"
explicit = out / ".worker.nebula-run-v1"
disable = "--no-run-cache"
base = [binary, "run", source, "--no-build", "-o", artifact]
bounded = ["--run-timeout-ms", "10000"]


def invoke(*flags, code=0, args=base, clean=True):
    res = subprocess.run(
        [*args, *flags],
        check=False,
        cwd=root,
        text=True,
        capture_output=True,
        timeout=115,
    )
    assert res.returncode == code, (res.args, res.returncode, res.stdout, res.stderr)
    if clean:
        assert not list(out.glob(".nebula-exec*")), res
    return res


def build(label):
    source.write_text(
        """import std::fs
import std::task
import std::time

async fn main() -> Int {
  if argc() != 3 || argv(0) != argv(1) { return 40 }
  if argv(2) == "hang" { await sleep(millis(30000)) }
  if argv(2) == "hold" {
    match write_string("started", "ready") {
      Ok(_) => {}
      Err(_) => { return 41 }
    }
    let waiting = true
    while waiting {
      match exists("release") {
        Ok(done) => { waiting = !done }
        Err(_) => { return 42 }
      }
      if waiting { await sleep(millis(10)) }
    }
  }
  print("LABEL")
  if argv(2) == "fail" { return 44 }
  return 0
}
""".replace("LABEL", label),
        encoding="utf-8",
    )
    invoke(args=[binary, "build", source, "-o", artifact])
    assert artifact.is_file() and metadata.is_file()


def run(*flags, mode="ok", **kw):
    return invoke(*bounded, *flags, "--", artifact, mode, **kw)


def check_snapshot(previous=None):
    directory = storage.lstat()
    assert stat.S_ISDIR(directory.st_mode) and stat.S_IMODE(directory.st_mode) == 0o700
    assert directory.st_uid == os.geteuid()
    st = cache.lstat()
    assert stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o400
    assert st.st_uid == os.geteuid() and st.st_nlink == 1
    assert st.st_ino != artifact.lstat().st_ino and not explicit.exists()
    assert cache.read_bytes() == artifact.read_bytes()
    if previous is not None:
        assert st.st_ino == previous
    return st.st_ino


def exercise():
    import fcntl

    assert not cache.exists()
    # Simulate a publisher with an unrelated sibling or an ordinary
    # directory. The private snapshot storage policy must not apply.
    orig = metadata.read_bytes()
    metadata.write_bytes(b"broken\n")
    fresh = run()
    assert fresh.stdout == "alpha\n" and "snapshot fresh" in fresh.stderr
    metadata.write_bytes(orig)
    backup = root / "sidecar"
    metadata.rename(backup)
    metadata.symlink_to(backup)
    assert "no private build pair" in run().stderr and metadata.is_symlink()
    metadata.unlink()
    backup.rename(metadata)
    out.chmod(0o777)
    denied = run(code=1)
    assert not denied.stdout and "NBL-CLI-EXEC-LEASE-PATH" in denied.stderr
    out.chmod(0o1700)
    assert "outside an owner-controlled output" in run().stderr
    out.chmod(0o755)
    artifact.chmod(0o775)
    assert "no private build pair" in run().stderr
    artifact.chmod(0o755)
    assert not storage.exists() and not explicit.exists()
    outside = root / "unrelated"
    outside.mkdir(0o700)
    storage.symlink_to(outside, target_is_directory=True)
    assert "open run directory" in run(code=125).stderr
    assert storage.is_symlink() and not list(outside.iterdir())
    storage.unlink()
    assert "executed copy discarded" in run(mode="fail", code=44).stderr
    assert not cache.exists()
    assert "miss, retained" in run().stderr
    warm = check_snapshot()
    storage.chmod(0o755)
    assert "run directory identity" in run(code=125).stderr
    storage.chmod(0o700)
    check_snapshot(warm)
    result = run()
    assert "hit, retained" in result.stderr and result.stdout == "alpha\n"
    check_snapshot(warm)
    with metadata.open("rb") as guard:
        fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        contender = run()
        assert "fresh, busy slot" in contender.stderr and contender.stdout == "alpha\n"
    check_snapshot(warm)
    with cache.open("rb") as fd:
        fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        busy = run()
        assert busy.stdout == "alpha\n" and "fresh, busy slot" in busy.stderr
    check_snapshot(warm)

    alias = root / "second"
    os.link(cache, alias)
    rejected = run(code=125)
    assert not rejected.stdout and "refused before launch" in rejected.stderr
    assert cache.samefile(alias)
    alias.unlink()
    check_snapshot(warm)
    cache.rename(alias)
    cache.symlink_to(alias)
    assert "not a regular file" in run(code=125).stderr
    assert cache.is_symlink() and run(disable).stdout == "alpha\n"
    assert invoke("--", artifact, "ok").stdout == "alpha\n"
    cache.unlink()
    alias.rename(cache)
    assert "executed copy discarded" in run(mode="fail", code=44).stderr
    changed = check_snapshot()
    assert changed != warm
    timed = invoke("--run-timeout-ms", "250", "--", artifact, "hang", code=124)
    assert (
        "cleanup confirmed" in timed.stderr
        and "executed copy discarded" in timed.stderr
    )
    assert check_snapshot() != changed

    # The old, locked inode cannot be promoted or executed after a rebuild.
    old = cache.read_bytes()
    build("beta-with-a-different-length")
    assert artifact.read_bytes() != old
    current = metadata.read_bytes()
    metadata.write_bytes(orig)
    cold = run()
    assert "no matching hosted metadata" in cold.stderr
    assert cold.stdout == "beta-with-a-different-length\n" and cache.read_bytes() == old
    metadata.write_bytes(current)
    failed = run(mode="fail", code=44)
    assert "refresh, executed copy discarded" in failed.stderr
    assert cache.read_bytes() == old
    renewed = run()
    assert "refresh, retained" in renewed.stderr
    assert renewed.stdout == "beta-with-a-different-length\n"
    check_snapshot()

    # No attempt to launch a cache hit after source policy rejection.
    artifact.chmod(0o600)
    denied = run(code=1)
    assert not denied.stdout and "NBL-CLI-EXEC-LEASE-PATH" in denied.stderr
    artifact.chmod(0o700)
    cache.chmod(0o600)
    with cache.open("r+b") as f:
        original = f.read(1)
        f.seek(0)
        f.write(bytes([original[0] ^ 1]))
    cache.chmod(0o400)
    corrupt = run(code=125)
    assert not corrupt.stdout and "content mismatch" in corrupt.stderr
    assert cache.read_bytes() != artifact.read_bytes()
    cache.unlink()

    # An ordinary concurrent invocation may launch its own verified copy.
    # It cannot displace the first owner's reservation or run twice.
    for event in ("miss", "hit"):
        prior = None if event == "miss" else check_snapshot()
        with subprocess.Popen(
            [*base, *bounded, "--", artifact, "hold"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=root,
        ) as parent:
            try:
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline and not (root / "started").exists():
                    time.sleep(0.01)
                assert (root / "started").exists()
                during = cache.stat()
                assert during.st_ino != prior
                assert during.st_size == (
                    0 if prior is None else artifact.stat().st_size
                )
                other = run(clean=False)
                assert other.stdout == "beta-with-a-different-length\n"
                assert "fresh, busy slot" in other.stderr
                assert cache.stat().st_ino == during.st_ino
            finally:
                (root / "release").touch()
                output, error = parent.communicate(timeout=12)
            assert parent.returncode == 0 and event + ", retained" in error
            assert output == "beta-with-a-different-length\n"
        check_snapshot(prior)
        (root / "started").unlink()
        (root / "release").unlink()
        assert not list(out.glob(".nebula-exec*"))


def publication():
    package = root / "package"
    registry = root / "registry"
    headers = package / "include"
    headers.mkdir(parents=True)
    (package / "src").mkdir()
    registry.mkdir()
    (package / "src/lib.nb").write_text("module lib\n", encoding="ascii")
    (package / "nebula.toml").write_text(
        'schema_version = 1\n\n[package]\nname = "private-output-test"\n'
        'version = "1.0.0"\nentry = "src/lib.nb"\nsrc_dir = "src"\n\n'
        '[native]\ninclude_dirs = ["include"]\n',
        encoding="ascii",
    )
    target = registry / "private-output-test/1.0.0"
    for name in (
        cache.name,
        explicit.name,
        ".nebula-exec-0123456789abcdef-0-0.exe",
        "worker.h",
    ):
        member = headers / name
        member.write_bytes(b"test file\n")
        proc = subprocess.run(
            [binary, "publish", package],
            env=dict(os.environ, NEBULA_REGISTRY_ROOT=str(registry)),
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if name == "worker.h":
            assert (
                proc.returncode == 0
                and (target / "include" / name).read_bytes() == member.read_bytes()
            )
        else:
            assert proc.returncode == 1 and "NBL-CLI-PUBLISH-FILE" in proc.stderr
            assert "private execution file" in proc.stderr and not target.exists()
        member.unlink()


for flags in (("--run-cache", disable), (disable, "--run-cache")):
    assert "conflicts" in invoke(*bounded, *flags, code=2).stderr
assert "duplicate option" in invoke(disable, disable, code=2).stderr
assert (
    "unknown option" in invoke(disable, code=2, args=[binary, "build", source]).stderr
)
if sys.platform == "darwin":
    os.umask(0o022)
    build("alpha")
    assert run(disable).stdout == "alpha\n" and not storage.exists()
    exercise()
else:
    source.write_text("fn main() -> Int { return 0 }\n", encoding="utf-8")
    invoke(args=[binary, "run", source, disable, *bounded])
    assert not list(root.rglob("*.nebula-run-*-v1"))
publication()
print("default-execution-ok")
