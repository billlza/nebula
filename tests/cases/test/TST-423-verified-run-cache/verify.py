"""Exercise the real CLI and the owner-private execution files it creates."""

import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

root = Path("work/cached-run").resolve()
root.mkdir(parents=True)
binary = os.environ["NEBULA_BINARY"]
source = root / "main.nb"
source.write_text(
    """import std::fs
import std::task
import std::time

async fn main() -> Int {
  if argc() != 3 || argv(0) != argv(1) { return 46 }
  if argv(2) == "wait" {
    match write_string("child.ready", "ready") {
      Ok(_) => {}
      Err(_) => { return 47 }
    }
    let waiting = true
    while waiting {
      match exists("child.finish") {
        Ok(done) => { waiting = !done }
        Err(_) => { return 48 }
      }
      if waiting { await sleep(millis(20)) }
    }
  }
  if argv(2) == "hang" { await sleep(millis(30000)) }
  if argv(2) == "fail" { return 42 }
  print(argv(2))
  return 0
}
""",
    encoding="utf-8",
)
artifact = root / "worker"
slot = root / ".worker.nebula-run-v1"
args = [binary, "run", source, "-o", artifact]
cache = "--run-cache"
timer = "--run-timeout-ms"
flags = ["--no-build", timer, "10000", cache]


def run(*options, code=0, command=args, check_clean=True):
    r = subprocess.run(
        [*command, *options],
        check=False,
        text=True,
        capture_output=True,
        timeout=100,
        cwd=root,
    )
    assert r.returncode == code, (options, r.returncode, r.stdout, r.stderr)
    if check_clean:
        assert not list(root.rglob(".nebula-exec*"))
    return r


def cached(arg="done", code=0, ms="10000", check_clean=True):
    return run(
        "--no-build",
        timer,
        ms,
        cache,
        "--",
        artifact,
        arg,
        code=code,
        check_clean=check_clean,
    )


for opts in ([cache], [cache, timer, "10"], ["--no-build", cache], [*flags, "--reuse"]):
    assert "requires --no-build" in run(*opts, code=2).stderr
assert "duplicate option" in run(*flags, cache, code=2).stderr
assert "unknown option" in run(cache, code=2, command=[binary, "build", source]).stderr
assert not artifact.exists()
if sys.platform != "darwin":
    assert "only supported on macOS" in run(*flags, code=2).stderr
    assert not slot.exists() and not artifact.exists()
else:
    import fcntl

    assert run(timer, "10000", "--", artifact, cache).stdout.strip() == cache
    assert not slot.exists()
    original = artifact.read_bytes()
    public_id = artifact.stat().st_ino

    def idle():
        info = slot.lstat()
        assert stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o400
        assert info.st_uid == os.geteuid() and info.st_nlink == 1
        assert info.st_ino != public_id and slot.read_bytes() == original
        return info.st_ino

    def denied(reason):
        r = cached(code=125)
        assert (
            not r.stdout and reason in r.stderr and "refused before launch" in r.stderr
        ), r

    assert "miss, retained" in cached().stderr
    warm = idle()
    second = cached("again")
    assert "hit, retained" in second.stderr and second.stdout.strip() == "again"
    assert idle() == warm and artifact.stat().st_ino == public_id
    plain = run("--no-build", timer, "10000", "--", artifact, "plain")
    assert (
        plain.stdout.strip() == "plain"
        and "[run-cache]" not in plain.stderr
        and idle() == warm
    )

    # Cache membership never substitutes for the current source checks.
    def invalid_source(code):
        result = cached(code=1)
        assert not result.stdout and code in result.stderr and idle() == warm

    preserved = root / "public-original"
    artifact.rename(preserved)
    invalid_source("NBL-CLI-NOBUILD-MISSING")
    artifact.symlink_to(preserved)
    invalid_source("NBL-CLI-EXEC-LEASE-PATH")
    artifact.unlink()
    artifact.write_bytes(original)
    artifact.chmod(0o600)
    invalid_source("NBL-CLI-EXEC-LEASE-PATH")
    artifact.chmod(0o700)
    subprocess.run(
        [
            "/usr/bin/xattr",
            "-w",
            "com.apple.quarantine",
            "0081;63735abf;LocalTest;",
            artifact,
        ],
        check=True,
        timeout=10,
    )
    invalid_source("NBL-CLI-EXEC-LEASE-PATH")
    artifact.unlink()
    preserved.rename(artifact)
    with slot.open("rb") as ref:
        fcntl.flock(ref.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        denied("lock cache slot")
    assert idle() == warm
    alias = root / "unrelated"
    os.link(slot, alias)
    denied("permissions changed")
    assert os.path.samefile(slot, alias)
    alias.unlink()
    slot.chmod(0o600)
    denied("permissions changed")
    slot.chmod(0o400)
    assert idle() == warm
    backup = root / "idle"
    slot.rename(backup)
    slot.symlink_to(backup)
    denied("not a regular file")
    assert slot.is_symlink()
    slot.unlink()
    os.mkfifo(slot)
    denied("not a regular file")
    slot.unlink()
    slot.write_bytes(original)
    slot.chmod(0o400)
    denied("cache marker")
    slot.unlink()
    backup.rename(slot)
    slot.chmod(0o600)
    subprocess.run(
        ["/usr/bin/xattr", "-w", "org.nebula.unexpected", "test", slot],
        check=True,
        timeout=10,
    )
    slot.chmod(0o400)
    denied("unexpected extended attribute")
    slot.unlink()
    assert "miss, retained" in cached().stderr
    warm = idle()

    # Deny stale content even if the unattended caller has an intact lease.
    def change_file(path, mode):
        path.chmod(0o600)
        with path.open("r+b") as stream:
            stream.seek(-1, 2)
            stream.write(bytes([original[-1] ^ 1]))
        path.chmod(mode)

    change_file(slot, 0o400)
    denied("content mismatch")
    assert slot.stat().st_ino == warm and slot.read_bytes() != original
    slot.unlink()
    assert "miss, retained" in cached().stderr
    warm = idle()
    alt = root / "saved"
    artifact.rename(alt)
    artifact.write_bytes(original)
    change_file(artifact, 0o700)
    denied("stale cache marker")
    assert idle() == warm
    artifact.unlink()
    alt.rename(artifact)
    assert artifact.stat().st_ino == public_id and artifact.read_bytes() == original

    assert "executed copy discarded" in cached("fail", 42).stderr
    cold = idle()
    assert cold != warm
    timeout = cached("hang", 124, "300")
    assert (
        "run timeout after 300 ms" in timeout.stderr
        and "cleanup confirmed" in timeout.stderr
    )
    assert idle() != cold
    assert "hit, retained" in cached().stderr

    def compete(*, warm, replace_slot=False):
        ready = root / "child.ready"
        finish = root / "child.finish"
        ready.unlink(missing_ok=True)
        finish.unlink(missing_ok=True)
        if not warm:
            slot.unlink()
        with subprocess.Popen(
            [*args, *flags, "--", artifact, "wait"],
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as child:
            deadline = time.monotonic() + 7
            try:
                while (
                    not ready.exists()
                    and child.poll() is None
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.01)
                assert ready.exists() and child.poll() is None
                assert stat.S_IMODE(slot.stat().st_mode) == 0o400
                if warm:
                    idle()
                else:
                    assert slot.stat().st_size == 0
                rival = cached("rival", code=125, check_clean=False)
                assert "lock cache slot" in rival.stderr and not rival.stdout
                if replace_slot:
                    slot.unlink()
                    slot.write_bytes(b"preserve")
                    finish.write_text("done")
                else:
                    child.send_signal(signal.SIGTERM)
                out, err = child.communicate(timeout=7)
            finally:
                if child.poll() is None:
                    child.terminate()
                    child.wait(timeout=6)
            if replace_slot:
                assert (
                    child.returncode == 125
                    and out.strip() == "wait"
                    and "retention failed" in err
                ), (child.returncode, out, err)
                assert slot.read_bytes() == b"preserve"
                slot.unlink()
            else:
                assert child.returncode == -signal.SIGTERM and not out, (
                    child.returncode,
                    err,
                )
                assert slot.exists() == warm
        assert not list(root.glob(".nebula-exec*"))

    compete(warm=True)
    compete(warm=False)
    assert "executed copy discarded" in cached("fail", 42).stderr and not slot.exists()
    assert (
        "cleanup confirmed" in cached("hang", 124, "200").stderr and not slot.exists()
    )
    assert "miss, retained" in cached().stderr
    compete(warm=True, replace_slot=True)
    assert "miss, retained" in cached().stderr
    compete(warm=False, replace_slot=True)
    assert cached().stdout.strip() == "done"
    assert artifact.read_bytes() == original and artifact.stat().st_ino == public_id

print("verified-run-cache-ok")
