"""Parsing shared by the service and application benchmark runners."""

from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any


def toolchain_record(path: str) -> dict[str, Any]:
    """Distinguish optional missing tools from installed tools with failed version probes."""
    if not path:
        return {"available": False, "path": "", "version": ""}
    record: dict[str, Any] = {"available": True, "path": path, "version": ""}
    try:
        result = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError) as exc:
        record["version_error"] = str(exc)
        return record
    text = (result.stdout or result.stderr).strip()
    if result.returncode:
        record["version_error"] = f"version probe exited with status {result.returncode}"
    elif not text:
        record["version_error"] = "empty version output"
    else:
        record["version"] = text.splitlines()[0]
    return record


class InvalidMeasurement(ValueError):
    """The workload completed without a usable measurement."""


def percentile(sorted_samples: list[float], fraction: float) -> float:
    if not sorted_samples:
        raise InvalidMeasurement("cannot compute percentile of an empty sample set")
    index = round((len(sorted_samples) - 1) * fraction)
    return sorted_samples[min(max(index, 0), len(sorted_samples) - 1)]


_TEXT = ("clock", "platform", "perf_capability", "perf_counters", "perf_reason")
_COUNTS = ("warmup_iterations", "measure_iterations", "samples")
_TIMINGS = ("p50_ms", "p90_ms", "p99_ms", "mean_ms", "stddev_ms", "throughput_ops_s")
_MEMORY = ("p50_rss_mib", "p90_rss_mib", "p99_rss_mib", "mean_rss_mib", "max_rss_mib", "steady_state_seconds")
_NUMBER = re.compile(r"[+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _fields(
    data: dict[str, Any], counts: tuple[str, ...], measurements: tuple[str, ...], prefix: str = ""
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key in _TEXT:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise InvalidMeasurement(f"missing or invalid benchmark label: {prefix}{key}")
        result[key] = value
    for key in counts:
        value = data.get(key)
        if isinstance(value, str) and len(value) <= 10 and value.isascii() and value.isdecimal():
            value = int(value)
        if type(value) is not int or not 0 <= value <= 0xFFFFFFFF:
            raise InvalidMeasurement(f"missing or invalid benchmark count: {prefix}{key}")
        result[key] = value
    for key in measurements:
        value = data.get(key)
        if isinstance(value, bool) or not (
            isinstance(value, (float, int)) or isinstance(value, str) and _NUMBER.fullmatch(value)
        ):
            raise InvalidMeasurement(f"missing or invalid benchmark metric: {prefix}{key}")
        try:
            number = float(value)
        except (OverflowError, ValueError) as exc:
            raise InvalidMeasurement(f"invalid benchmark metric: {prefix}{key}") from exc
        if not math.isfinite(number) or number < 0:
            raise InvalidMeasurement(f"negative or non-finite benchmark metric: {prefix}{key}")
        result[key] = number
    return result


def normalize_latency_metrics(data: dict[str, Any], *, prefix: str = "") -> dict[str, Any]:
    values = _fields(data, _COUNTS, _TIMINGS, prefix)
    if not values["samples"] or values["samples"] != values["measure_iterations"]:
        raise InvalidMeasurement(f"{prefix}samples must equal the positive measurement count")
    if not values["p50_ms"] <= values["p90_ms"] <= values["p99_ms"]:
        raise InvalidMeasurement(f"unordered percentiles: {prefix}p50_ms, {prefix}p90_ms, {prefix}p99_ms")
    for key in ("mean_ms", "throughput_ops_s"):
        if not values[key]:
            raise InvalidMeasurement(f"{prefix}{key} must be positive")
    return values


def _comparison_metrics(data: object, side: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise InvalidMeasurement(f"{side}.metrics must be an object")
    values = normalize_latency_metrics(data, prefix=f"{side}.")
    # A zero percentile can be reported at coarse clock resolutions but cannot
    # serve as a positive baseline for a relative latency comparison.
    if not values["p99_ms"]:
        raise InvalidMeasurement(f"{side}.p99_ms must be positive for comparison")
    return values


def latency_ratios(nebula: object, reference: object) -> dict[str, float]:
    left = _comparison_metrics(nebula, "nebula")
    right = _comparison_metrics(reference, "reference")
    ratios: dict[str, float] = {}
    for key in ("mean_ms", "p99_ms", "throughput_ops_s"):
        ratio = left[key] / right[key]
        if not math.isfinite(ratio) or ratio <= 0:
            raise InvalidMeasurement(f"non-finite or non-positive ratio: {key}")
        ratios[f"nebula_to_reference_{key}"] = ratio
    return ratios


def normalize_memory_metrics(data: dict[str, Any]) -> dict[str, Any]:
    values = _fields(data, ("samples",), _MEMORY)
    if data.get("metric_kind") != "resident_memory" or data.get("unit") != "MiB":
        raise InvalidMeasurement("expected resident memory in MiB")
    if not values["samples"] or not values["steady_state_seconds"]:
        raise InvalidMeasurement("resident-memory sampling requires a positive duration and sample count")
    if not 0 < values["p50_rss_mib"] <= values["p90_rss_mib"] <= values["p99_rss_mib"] <= values["max_rss_mib"]:
        raise InvalidMeasurement("resident-memory percentiles are not ordered")
    if not 0 < values["mean_rss_mib"] <= values["max_rss_mib"]:
        raise InvalidMeasurement("invalid resident-memory mean")
    return dict(values, metric_kind="resident_memory", unit="MiB")


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key, value in pairs:
        if key in fields:
            raise InvalidMeasurement(f"duplicate benchmark field: {key}")
        fields[key] = value
    return fields


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise InvalidMeasurement("non-finite number in benchmark JSON")
    return value


def parse_benchmark_json(text: str) -> dict[str, Any]:
    """Read one object without silently overwriting duplicate fields at any depth."""
    try:
        data = json.loads(
            text, object_pairs_hook=_unique_fields, parse_constant=_finite_float, parse_float=_finite_float
        )
    except InvalidMeasurement:
        raise
    except (ValueError, RecursionError) as exc:
        raise InvalidMeasurement(f"invalid benchmark JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise InvalidMeasurement("benchmark JSON must be an object")
    return data


def parse_bench_output(text: str) -> dict[str, Any]:
    result = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith(("NEBULA_BENCH ", "BACKEND_CRYPTO_BENCH ")):
            pairs = []
            for token in line.split()[1:]:
                key, sep, value = token.partition("=")
                if not key or not sep or not value:
                    raise InvalidMeasurement("incomplete key/value benchmark field")
                pairs.append((key, value))
            data = _unique_fields(pairs)
        elif line.startswith("{") and any(f'"{key}"' in line for key in _COUNTS + _TIMINGS):
            data = parse_benchmark_json(line)
        else:
            continue
        if result is not None:
            raise InvalidMeasurement("multiple benchmark records in one workload")
        result = normalize_latency_metrics(data)
    if result is None:
        raise InvalidMeasurement("missing benchmark measurements")
    return result


def parse_package_benchmark(text: str) -> dict[str, Any]:
    metrics = parse_bench_output(text)
    # The driver prints both values with six significant digits. Their product
    # recovers the number of calls per iteration, allowing for two roundings.
    if not math.isclose(metrics["mean_ms"] * metrics["throughput_ops_s"], 1000.0, rel_tol=1e-5):
        raise InvalidMeasurement("expected exactly one package benchmark per iteration")
    return metrics


def run_package_benchmark(binary: Path, project: Path, cwd: Path, workload_id: str) -> dict[str, Any]:
    """Measure one named workload even if imported packages also declare benchmarks."""
    name = f"bench_{workload_id}"
    bench = subprocess.run(
        [str(binary), "bench", "--dir", str(project), "--bench-name", name],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    result: dict[str, Any] = {
        "benchmark_name": name,
        "project_dir": str(project),
        "returncode": bench.returncode,
        "stdout": bench.stdout,
        "stderr": bench.stderr,
        "metrics": {},
    }
    if bench.returncode:
        result["status"] = "bench_failed"
        return result
    try:
        result["metrics"] = parse_package_benchmark(bench.stdout + "\n" + bench.stderr)
    except InvalidMeasurement as exc:
        result["status"] = "parse_failed"
        result["stderr"] += f"\n{exc}"
        return result
    result["status"] = "ok"
    return result
