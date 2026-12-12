"""Run paired, fresh-process Nebula checks on identical inputs and reject diagnostic drift."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = (
    "benchmarks/app_platform/nebula/service_json_db_crud",
    "examples/thin_host_media_player",
    "examples/release_control_plane_workspace",
)


def source(kind: str, size: int) -> str:
    lines = ["fn compute(input: Int) -> Int {", "  let v0 = input + 1"]
    for i in range(1, size):
        if kind == "reassign":
            lines.append("  v0 = v0 + 1")
        else:
            lines.append(f"  let v{i} = v{i - 1} + 1")
        if kind == "branch" and i % 32 == 0:
            lines.append(f"  if v{i} > 0 {{ v{i} = v{i} + 2 }}")
    result = {"dead": "input", "reassign": "v0"}.get(kind, f"v{size - 1}")
    lines.extend([f"  return {result}", "}", "fn main() -> Int { return compute(1) }"])
    return "\n".join(lines) + "\n"


def check(binary: Path, case: Path) -> tuple[float, bytes, bytes]:
    start = time.perf_counter_ns()
    result = subprocess.run(
        [str(binary), "check", str(case), "--profile", "deep", "--diag-format", "json"],
        cwd=ROOT,
        capture_output=True,
        timeout=60,
        check=False,
    )
    elapsed = (time.perf_counter_ns() - start) / 1_000_000
    if result.returncode or b"ok: check passed" not in result.stderr:
        raise SystemExit(f"{binary} failed on {case} ({result.returncode}): {result.stderr!r}")
    return elapsed, result.stdout, result.stderr


def measure(binaries: dict[str, Path], case: Path, rounds: int) -> dict:
    samples: dict[str, list[float]] = {label: [] for label in binaries}
    reference = None
    for i in range(-1, rounds):
        order = list(binaries)
        if i % 2:
            order.reverse()
        for label in order:
            elapsed, stdout, stderr = check(binaries[label], case)
            if reference is None:
                reference = (stdout, stderr)
            elif (stdout, stderr) != reference:
                raise SystemExit(f"diagnostics changed for {case} on {label} in round {i}")
            if i >= 0:
                samples[label].append(elapsed)
    median = {label: statistics.median(values) for label, values in samples.items()}
    return {
        "samples_ms": samples,
        "median_ms": median,
        "speedup": median["baseline"] / median["candidate"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=8)
    args = parser.parse_args()
    if args.rounds < 2 or args.rounds % 2:
        parser.error("--rounds must be a positive even number to balance execution order")
    binaries = {"baseline": args.baseline.resolve(), "candidate": args.candidate.resolve()}
    results = {}
    with tempfile.TemporaryDirectory(prefix="nebula-analysis-") as tmp:
        for size in (256, 512, 1024):
            for kind in ("chain", "branch", "dead", "reassign"):
                # Old compilers walk sibling files when loading standalone input.
                # Keep previous benchmark sizes out of every timed sample.
                directory = Path(tmp) / f"{kind}-{size}"
                directory.mkdir()
                case = directory / f"{kind}-{size}.nb"
                case.write_text(source(kind, size), encoding="utf-8")
                results[case.name] = measure(binaries, case, args.rounds)
        directory = Path(tmp) / "standalone"
        directory.mkdir()
        case = directory / "main.nb"
        case.write_text(source("chain", 64), encoding="utf-8")
        results["standalone-alone"] = measure(binaries, case, args.rounds)
        siblings = directory / "unrelated"
        siblings.mkdir()
        for i in range(512):
            (siblings / f"module-{i}.nb").write_text(
                f"module unrelated{i}\nfn id{i}(input: Int) -> Int {{ return input }}\n",
                encoding="utf-8",
            )
        results["standalone-512-siblings"] = measure(binaries, case, args.rounds)
        for name in PROJECTS:
            results[name] = measure(binaries, ROOT / name, args.rounds)
    print(json.dumps({
        "platform": platform.platform(),
        "binary_sha256": {
            label: hashlib.sha256(path.read_bytes()).hexdigest() for label, path in binaries.items()
        },
        "profile": "deep",
        "rounds": args.rounds,
        "warmups": 1,
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
