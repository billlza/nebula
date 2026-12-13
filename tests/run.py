#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from lib.case_loader import CaseLoadError, load_cases
from lib.freestanding_toolchain_fixture import (
    FREESTANDING_TOOLCHAIN_TAG,
    FreestandingToolchainFixtureError,
    prepared_freestanding_toolchain,
)
from lib.report import render_json, render_junit, render_perf_json, render_text
from lib.runner import CaseExecutionOverride, RunnerConfig, run_cases


def repo_version() -> str:
    tests_root = Path(__file__).resolve().parent
    version_file = tests_root.parent / "VERSION"
    return version_file.read_text(encoding="utf-8").strip()


def write_report(path: str, content: str) -> None:
    out_path = Path(path)
    if out_path.parent != Path("."):
        out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content + ("\n" if content and not content.endswith("\n") else ""), encoding="utf-8")


def freestanding_fixture_error_result(
    cases: list[dict[str, object]], error: BaseException
) -> dict[str, object]:
    affected = [
        str(case.get("id", "<unknown>"))
        for case in cases
        if FREESTANDING_TOOLCHAIN_TAG in case.get("tags", [])
    ]
    detail = f"{type(error).__name__}: {error}"
    if affected:
        detail += f"; affected cases: {', '.join(affected)}"
    return {
        "id": "INFRA-FREESTANDING-TOOLCHAIN-FIXTURE",
        "suite": "infrastructure",
        "status": "infrastructure_error",
        "duration_ms": 0,
        "rc": 125,
        "matched_assertions": 0,
        "budget_warning_count": 0,
        "fail_reason": f"freestanding test toolchain infrastructure failure: {detail}",
        "skip_reason": "",
        "infrastructure_error": detail,
        "sandbox": "",
        "steps": [],
        "output": f"[nebula-test-infrastructure] {detail}\n",
    }


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=f"Nebula v{repo_version()} contract test harness")
    p.add_argument(
        "--suite",
        choices=["all", "check", "build", "run", "test", "bench", "safety", "abi"],
        default="all",
        help="case suite to run",
    )
    p.add_argument("--filter", default="*", help="glob pattern for case id")
    p.add_argument(
        "--exclude-tags",
        default="",
        help=(
            "comma-separated case tags to exclude before execution (not reported as skipped); "
            "useful in sandboxed CI"
        ),
    )
    p.add_argument(
        "--shard",
        default="",
        help="run a deterministic subset: 'INDEX/TOTAL' (1-based), e.g. '2/4'",
    )
    p.add_argument(
        "--balance-shards",
        action="store_true",
        help="use the CI cost estimates and account for CTest on shard one",
    )
    p.add_argument(
        "--progress",
        action="store_true",
        help="flush each case name and final status to stderr during execution",
    )
    p.add_argument(
        "--report",
        choices=["text", "json", "junit"],
        default="text",
        help="output report format",
    )
    p.add_argument("--keep-temp", action="store_true", help="preserve per-case temp sandboxes")
    p.add_argument(
        "--fail-on-skip",
        action="store_true",
        help="return nonzero when any selected case is skipped by a declared precondition",
    )
    p.add_argument("--timeout", type=int, default=120, help="per-step timeout seconds")
    p.add_argument("--binary", default="", help="path to nebula binary (default: repo/build/nebula)")
    p.add_argument("--text-out", default="", help="optional path to write text report")
    p.add_argument("--json-out", default="", help="optional path to write JSON report")
    p.add_argument("--junit-out", default="", help="optional path to write JUnit XML report")
    p.add_argument(
        "--perf-json-out",
        default="",
        help="optional path to write non-gating performance summary JSON",
    )
    p.add_argument(
        "--perf-top",
        type=int,
        default=10,
        help="number of slowest cases to include in perf report",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    if args.timeout <= 0:
        sys.stderr.write("error: --timeout must be greater than zero\n")
        return 2
    if args.perf_top < 0:
        sys.stderr.write("error: --perf-top must be >= 0\n")
        return 2

    shard: tuple[int, int] | None = None
    if args.balance_shards and not args.shard:
        sys.stderr.write("error: --balance-shards requires --shard\n")
        return 2
    if args.shard:
        try:
            index_str, total_str = args.shard.split("/", 1)
            index, total = int(index_str), int(total_str)
        except ValueError:
            sys.stderr.write("error: --shard must be 'INDEX/TOTAL', e.g. '2/4'\n")
            return 2
        if total < 1 or index < 1 or index > total:
            sys.stderr.write(f"error: --shard out of range: {args.shard}\n")
            return 2
        shard = (index, total)

    exclude_tags = {t.strip() for t in args.exclude_tags.split(",") if t.strip()}

    tests_root = Path(__file__).resolve().parent
    repo_root = tests_root.parent
    binary = Path(args.binary).resolve() if args.binary else (repo_root / "build" / "nebula")

    if not binary.exists():
        sys.stderr.write(
            f"error: nebula binary not found at {binary}\n"
            f"hint: run `cmake -S {repo_root} -B {repo_root / 'build'}` and `cmake --build {repo_root / 'build'} -j`\n"
        )
        return 2

    try:
        cases = load_cases(
            tests_root / "cases",
            suite=args.suite,
            filter_glob=args.filter,
            exclude_tags=exclude_tags,
            shard=shard,
            balance_shards=args.balance_shards,
        )
    except CaseLoadError as exc:
        sys.stderr.write(f"error: failed to load cases: {exc}\n")
        return 2

    if not cases:
        sys.stderr.write("error: no cases matched selected suite/filter\n")
        return 2

    results: list[dict[str, object]] = []
    try:
        with prepared_freestanding_toolchain(cases, tests_root, binary) as fixture:
            overrides: tuple[CaseExecutionOverride, ...] = ()
            if fixture is not None:
                overrides = (
                    CaseExecutionOverride(
                        tag=FREESTANDING_TOOLCHAIN_TAG,
                        binary=fixture.binary,
                        environment=(
                            (
                                "NEBULA_FREESTANDING_TOOLCHAIN_ROOT",
                                str(fixture.toolchain_root),
                            ),
                        ),
                    ),
                )
            cfg = RunnerConfig(
                binary=binary,
                tests_root=tests_root,
                keep_temp=args.keep_temp,
                timeout_sec=args.timeout,
                case_execution_overrides=overrides,
                removed_step_environment=("NEBULA_FREESTANDING_TOOLCHAIN_ROOT",),
                progress=sys.stderr if args.progress else None,
            )
            results = run_cases(cases, cfg)
    except (FreestandingToolchainFixtureError, OSError) as exc:
        results.append(freestanding_fixture_error_result(cases, exc))

    text_report = render_text(results)
    json_report = render_json(results)
    junit_report = render_junit(results)
    perf_report = render_perf_json(results, top_n=args.perf_top)

    if args.text_out:
        write_report(args.text_out, text_report)
    if args.json_out:
        write_report(args.json_out, json_report)
    if args.junit_out:
        write_report(args.junit_out, junit_report)
    if args.perf_json_out:
        write_report(args.perf_json_out, perf_report)

    if args.report == "text":
        print(text_report)
    elif args.report == "json":
        print(json_report)
    else:
        print(junit_report)

    has_failure = any(
        r["status"] in {"failed", "infrastructure_error"} for r in results
    )
    has_gating_skip = args.fail_on_skip and any(
        r["status"] == "skipped" for r in results
    )
    return 1 if has_failure or has_gating_skip else 0


if __name__ == "__main__":
    raise SystemExit(main())
