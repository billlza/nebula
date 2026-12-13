from __future__ import annotations

import json
import os
import platform as host_platform
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

from .assertions import evaluate_step_assertions
from .fs_sandbox import SandboxCreationError, cleanup_case_sandbox, make_case_sandbox
from .nebula_invoker import INFRASTRUCTURE_ERROR_RETURN_CODE, run_step


STATUS_PASSED = "passed"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"
STATUS_INFRASTRUCTURE_ERROR = "infrastructure_error"


@dataclass(frozen=True)
class CaseExecutionOverride:
    tag: str
    binary: Path
    environment: tuple[tuple[str, str], ...] = ()


class RunnerConfig:
    def __init__(
        self,
        binary: Path,
        tests_root: Path,
        keep_temp: bool,
        timeout_sec: int = 120,
        case_execution_overrides: tuple[CaseExecutionOverride, ...] = (),
        removed_step_environment: tuple[str, ...] = (),
        progress: TextIO | None = None,
    ):
        self.binary = binary
        self.tests_root = tests_root
        self.keep_temp = keep_temp
        self.timeout_sec = timeout_sec
        self.case_execution_overrides = case_execution_overrides
        self.removed_step_environment = removed_step_environment
        self.progress = progress


def _case_execution(
    case: dict[str, Any], cfg: RunnerConfig
) -> tuple[Path, dict[str, str]]:
    tags = set(case.get("tags", ()))
    matches = [override for override in cfg.case_execution_overrides if override.tag in tags]
    if len(matches) > 1:
        raise RuntimeError(f"case {case['id']} matched multiple execution overrides")
    if not matches:
        return cfg.binary, {}
    override = matches[0]
    return override.binary, dict(override.environment)


def _python_shim_dir(sandbox: Path) -> Path:
    shim_dir = sandbox / ".nebula-test-python"
    shim_dir.mkdir(parents=True, exist_ok=True)
    python = Path(sys.executable).resolve()
    if os.name == "nt":
        for name in ("python.cmd", "python3.cmd"):
            (shim_dir / name).write_text(f'@"{python}" %*\r\n', encoding="utf-8")
        return shim_dir

    for name in ("python", "python3"):
        target = shim_dir / name
        if target.exists() or target.is_symlink():
            target.unlink()
        target.symlink_to(python)
    return shim_dir


def _current_platform() -> str:
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "linux"
    if os.name == "nt" or sys.platform.startswith("win"):
        return "windows"
    return sys.platform


def _current_architecture() -> str:
    machine = host_platform.machine().strip().lower()
    if machine in {"amd64", "x86_64"}:
        return "x86_64"
    if machine in {"aarch64", "arm64"}:
        return "arm64"
    return machine


def _precondition_skip_reason(case: dict[str, Any]) -> str:
    preconditions = case.get("preconditions", {})
    if not preconditions:
        return ""

    unmet: list[str] = []
    platforms = preconditions.get("platforms", [])
    current_platform = _current_platform()
    if platforms and current_platform not in platforms:
        unmet.append(
            f"platform={current_platform} not in [{', '.join(platforms)}]"
        )

    architectures = preconditions.get("architectures", [])
    current_architecture = _current_architecture()
    if architectures and current_architecture not in architectures:
        unmet.append(
            f"architecture={current_architecture} not in [{', '.join(architectures)}]"
        )

    missing_tools = [
        tool
        for tool in preconditions.get("tools", [])
        if shutil.which(tool) is None
    ]
    if missing_tools:
        unmet.append(f"missing tools: {', '.join(missing_tools)}")

    missing_env = [
        name for name in preconditions.get("env", []) if not os.environ.get(name)
    ]
    if missing_env:
        unmet.append(f"missing environment: {', '.join(missing_env)}")

    if not unmet:
        return ""
    return f"{preconditions['reason']} ({'; '.join(unmet)})"


def run_cases(cases: list[dict[str, Any]], cfg: RunnerConfig) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    abort_suite = False
    progress = cfg.progress

    for position, case in enumerate(cases, start=1):
        # A hard job deadline can interrupt the suite before reports are written.
        # Keep each marker on one line and exclude commands, output and paths.
        if progress is not None:
            label = f"[case {position}/{len(cases)}]"
            name = json.dumps(case["id"], ensure_ascii=True)
            print(label, "start", name, file=progress, flush=True)
        t0 = time.perf_counter()
        sandbox: Path | None = None
        status = STATUS_PASSED
        fail_reason = ""
        skip_reason = ""
        matched_assertions = 0
        budget_warning_count = 0
        case_rc = 0
        all_output_parts: list[str] = []
        infrastructure_error = ""

        step_reports: list[dict[str, Any]] = []

        try:
            skip_reason = _precondition_skip_reason(case)
            if skip_reason:
                status = STATUS_SKIPPED
            else:
                case_binary, case_environment = _case_execution(case, cfg)
                sandbox = make_case_sandbox(case["id"], cfg.tests_root)
                python_shim = _python_shim_dir(sandbox)
                for idx, step in enumerate(case["steps"], start=1):
                    step_timeout = int(step.get("timeout", cfg.timeout_sec))
                    step_environment = {
                        "NEBULA_BINARY": str(case_binary),
                        "NEBULA_REPO_ROOT": str(cfg.tests_root.parent),
                        "NEBULA_TESTS_ROOT": str(cfg.tests_root),
                        "NEBULA_TEST_PYTHON": sys.executable,
                        "PYTHON": sys.executable,
                        "PATH": os.pathsep.join(
                            [str(python_shim), os.environ.get("PATH", "")]
                        ),
                    }
                    step_environment.update(case_environment)
                    step_result = run_step(
                        step,
                        case_binary,
                        sandbox,
                        timeout_sec=step_timeout,
                        extra_env=step_environment,
                        removed_env=cfg.removed_step_environment,
                    )
                    all_output_parts.append(
                        f"[step {idx}] {step_result['cmd_str']}\n{step_result['output']}"
                    )

                    case_rc = int(step_result["rc"])
                    step_infrastructure_error = str(
                        step_result.get("infrastructure_error", "")
                    )
                    if (
                        step_infrastructure_error
                        or case_rc == INFRASTRUCTURE_ERROR_RETURN_CODE
                    ):
                        status = STATUS_INFRASTRUCTURE_ERROR
                        case_rc = INFRASTRUCTURE_ERROR_RETURN_CODE
                        infrastructure_error = step_infrastructure_error or (
                            "step returned reserved test-infrastructure code 125"
                        )
                        fail_reason = (
                            f"step {idx}: test infrastructure failure: "
                            f"{infrastructure_error}"
                        )
                        step_reports.append(
                            {
                                "index": idx,
                                "cmd": step_result["cmd_str"],
                                "rc": step_result["rc"],
                                "duration_ms": step_result["duration_ms"],
                                "timed_out": step_result.get("timed_out", False),
                                "ok": False,
                                "fail_reason": fail_reason,
                                "infrastructure_error": infrastructure_error,
                                "diag_count": 0,
                                "budget_warning_count": 0,
                            }
                        )
                        abort_suite = True
                        break

                    assertion = evaluate_step_assertions(step, step_result, sandbox)
                    matched_assertions += assertion["matched_assertions"]
                    budget_warning_count += assertion["budget_warning_count"]

                    step_reports.append(
                        {
                            "index": idx,
                            "cmd": step_result["cmd_str"],
                            "rc": step_result["rc"],
                            "duration_ms": step_result["duration_ms"],
                            "timed_out": step_result.get("timed_out", False),
                            "ok": assertion["ok"],
                            "fail_reason": assertion["fail_reason"],
                            "infrastructure_error": "",
                            "diag_count": assertion["diag_count"],
                            "budget_warning_count": assertion["budget_warning_count"],
                        }
                    )

                    if not assertion["ok"]:
                        status = STATUS_FAILED
                        fail_reason = f"step {idx}: {assertion['fail_reason']}"
                        break
        except BaseException as exc:  # pragma: no cover - exercised through nested runner probes
            if not isinstance(exc, Exception):
                if sandbox is not None and not cfg.keep_temp:
                    try:
                        cleanup_case_sandbox(sandbox)
                    except OSError as cleanup_exc:
                        exc.add_note(
                            "case sandbox cleanup failed after cancellation: "
                            f"{cleanup_exc}; path={sandbox}"
                        )
                raise
            if (
                sandbox is None
                and isinstance(exc, SandboxCreationError)
                and exc.partial_path is not None
                and exc.partial_path.exists()
            ):
                sandbox = exc.partial_path
            status = STATUS_INFRASTRUCTURE_ERROR
            case_rc = INFRASTRUCTURE_ERROR_RETURN_CODE
            infrastructure_error = f"{type(exc).__name__}: {exc}"
            fail_reason = f"test runner infrastructure exception: {infrastructure_error}"
            all_output_parts.append(
                f"[nebula-test-infrastructure] {infrastructure_error}\n"
            )
            abort_suite = True

        duration_ms = int((time.perf_counter() - t0) * 1000)

        result = {
            "id": case["id"],
            "suite": case["suite"],
            "status": status,
            "duration_ms": duration_ms,
            "rc": case_rc,
            "matched_assertions": matched_assertions,
            "budget_warning_count": budget_warning_count,
            "fail_reason": fail_reason,
            "skip_reason": skip_reason,
            "infrastructure_error": infrastructure_error,
            "sandbox": (
                str(sandbox)
                if sandbox is not None
                and (
                    cfg.keep_temp
                    or status in {STATUS_FAILED, STATUS_INFRASTRUCTURE_ERROR}
                )
                else ""
            ),
            "steps": step_reports,
            "output": "\n".join(all_output_parts),
        }

        if not cfg.keep_temp and status == STATUS_PASSED and sandbox is not None:
            try:
                cleanup_case_sandbox(sandbox)
            except OSError as exc:
                result["status"] = STATUS_INFRASTRUCTURE_ERROR
                result["rc"] = INFRASTRUCTURE_ERROR_RETURN_CODE
                result["infrastructure_error"] = f"sandbox cleanup failed: {exc}"
                result["fail_reason"] = result["infrastructure_error"]
                result["sandbox"] = str(sandbox)
                abort_suite = True

        results.append(result)
        if progress is not None:
            print(
                label,
                result["status"],
                name,
                f"{duration_ms}ms",
                file=progress,
                flush=True,
            )
        if abort_suite:
            break

    return results
